"""The source recipes in docs/sources/recipes pass pm's own checks, against fakes.

Each recipe is a protocol, a manifest and an ingest. Here each goes through
the protocol parser, conformance, the left-out check and the twice-run on its
sample (source_checks.check_sample), then its fetch runs twice through pm's
runner (source_run) against a fake input, with identical items, and its map
twice on what fetch returned. The listing's hard flags belong to task
sources-approve; a stand-in in tests/source_recipe_fakes.py follows the
design's list.

No test here reaches real mail, Notes, Calendar, the Keychain or the network:
the IMAP server is a fake on 127.0.0.1, the script tool a fake program in the
temp folder, and every fetch runs with a guard (an audit hook put first in the
test copy of ingest.py) that ends the ingest on any other program, connection
or file write. The test copies do not contain the real tool's path at all.
"""
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from pmtool import cli, source_checks, source_protocol, source_run
from pmtool import source_records as wire
from tests import source_recipe_fakes as fakes

SINCE = "2026-11-19T09:00:00Z"
UNTIL = "2026-12-03T09:00:00Z"
CONTENT = {"notes-file-headings": "notes", "imap-folder": "mail",
           "apple-notes-folder": "notes", "apple-calendar": "calendar", "export-file": "other"}
# The one constant naming each recipe's place, and where the place is declared.
PLACE = {"notes-file-headings": "NOTES_FILE", "export-file": "EXPORT_FILE",
         "apple-notes-folder": "FOLDER", "apple-calendar": "CALENDAR", "imap-folder": "FOLDER"}
REAL_TOOL = "/usr/bin/osascript"
IMAP_VERBS = ("CAPABILITY", "LOGIN ", "EXAMINE ", "UID SEARCH ", "UID FETCH ", "LOGOUT")
PYTHON39 = "/Library/Developer/CommandLineTools/usr/bin/python3"


def recipe_version(name):
    return source_protocol.load_version(fakes.RECIPES / name, name=name)


def constants(name):
    """The module-level NAME = "literal" assignments of a recipe's ingest."""
    tree = ast.parse((fakes.RECIPES / name / "ingest.py").read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)):
            found[node.targets[0].id] = node.value.value
    return found


class _TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "pmhome"
        self.home.mkdir()
        self.log = self.root / "guard.log"

    def guarded(self, name, *, programs=(), hosts=(), **kwargs):
        folder = fakes.copy_recipe(name, self.root / ("v%d" % len(list(self.root.iterdir()))),
                                   guard=fakes.guard(self.log, programs=programs, hosts=hosts),
                                   **kwargs)
        return source_protocol.load_version(folder, name=name)

    def fetch_twice(self, version, secrets=None):
        """Fetch twice through pm's runner; the two outputs must be identical bytes."""
        secrets = {} if secrets is None else secrets
        first, items = source_run.fetch(version, SINCE, UNTIL, secrets, pm_home=self.home)
        second, again = source_run.fetch(version, SINCE, UNTIL, secrets, pm_home=self.home)
        self.assertEqual(first, second)
        self.assertEqual(items, again)
        return first, items

    def assert_reads_as_its_protocol(self, version, secrets=None):
        raw, items = self.fetch_twice(version, secrets)
        protocol = version.protocol
        self.assertEqual(items, protocol.sample_items)
        records = source_run.map_twice(version, items, SINCE, UNTIL, pm_home=self.home)
        self.assertEqual(wire.encode(records), wire.encode(protocol.sample_records))
        packed = source_run.run(version, SINCE, UNTIL, secrets or {}, pm_home=self.home)
        self.assertEqual(packed["records"], protocol.sample_records)
        self.assertFalse(packed["limited"])
        # The agent's own test, `pm source check-output`, agrees on both steps.
        for mode, data, count in (("fetch", raw, len(items)),
                                  ("map", wire.encode({"records": records}), len(records))):
            path = self.root / ("%s.json" % mode)
            path.write_bytes(data)
            self.assertEqual(self.check_output(version.folder, mode, path),
                             (0, {"items" if mode == "fetch" else "records": count}))
        log = fakes.guard_log(self.log)
        self.assertIn("installed", log)
        self.assertEqual([line for line in log if line.startswith("blocked")], [])
        return log

    def check_output(self, folder, mode, path):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--json", "source", "check-output", "--from", str(folder),
                             "--mode", mode, "--file", str(path)])
        return code, json.loads(out.getvalue())


class SourceRecipeShapeCase(unittest.TestCase):
    def test_each_recipe_is_three_files_that_parse_with_a_sample_input(self):
        self.assertEqual(sorted(path.name for path in fakes.RECIPES.iterdir() if path.is_dir()),
                         sorted(fakes.NAMES + ("samples",)))
        for name in fakes.NAMES:
            with self.subTest(name=name):
                version = recipe_version(name)
                self.assertEqual(version.manifest["content"], CONTENT[name])
                self.assertTrue(version.manifest["reaches"])
                self.assertEqual(list(version.protocol.secrets), version.manifest["secrets"])
                self.assertTrue(version.protocol.left_out)
                self.assertIn("about", fakes.sample_input(name))

    def test_the_place_is_one_constant_named_in_input_and_reaches(self):
        for name in fakes.NAMES:
            with self.subTest(name=name):
                version = recipe_version(name)
                place = constants(name)[PLACE[name]]
                protocol = version.files["protocol.md"].decode("utf-8")
                input_section = protocol.split("## Input", 1)[1].split("## ", 1)[0]
                self.assertIn("`%s`" % place, input_section)
                reaches = version.manifest["reaches"]
                if name in ("notes-file-headings", "export-file"):
                    self.assertEqual(reaches, [place])
                elif name == "imap-folder":
                    values = constants(name)
                    self.assertEqual(reaches, ["%s:%d" % (values["HOST"], values["PORT"])])
                    self.assertIsNone(values["CA_FILE"])
                else:
                    self.assertEqual(reaches[0], constants(name)["OSASCRIPT"])
                    self.assertEqual(reaches[0], REAL_TOOL)

    def test_python_39_syntax_stdlib_only_and_no_hard_flag(self):
        stdlib = getattr(sys, "stdlib_module_names", None)
        for name in fakes.NAMES:
            with self.subTest(name=name):
                version = recipe_version(name)
                code = version.files["ingest.py"].decode("utf-8")
                tree = ast.parse(code, feature_version=(3, 9))
                imported = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imported.update(alias.name.split(".")[0] for alias in node.names)
                    elif isinstance(node, ast.ImportFrom):
                        imported.add(node.module.split(".")[0])
                if stdlib is not None:
                    self.assertEqual(imported - set(stdlib), set())
                self.assertEqual(fakes.hard_flags(code, version.manifest), [])
                # Stricter than the design's rule (network allowed whenever
                # reaches is not empty): only the mail recipe talks to a host,
                # only the Apple ones run a program.
                network = imported & {"socket", "http", "urllib", "imaplib", "smtplib", "ssl"}
                programs = imported & {"subprocess"}
                self.assertEqual(bool(network), name == "imap-folder")
                self.assertEqual(bool(programs), name.startswith("apple-"))
                self.assertTrue(code.isascii(), "escape non-ASCII in the code")

    @unittest.skipUnless(os.path.exists(PYTHON39), "no Python 3.9 on this computer")
    def test_map_gives_the_sample_records_on_python_39(self):
        version_text = subprocess.run([PYTHON39, "-I", "-c", "import sys; print(sys.version_info[:2])"],
                                      capture_output=True, text=True, timeout=60).stdout
        if version_text.strip() != "(3, 9)":
            self.skipTest("the system Python is not 3.9")
        for name in fakes.NAMES:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as cwd:
                version = recipe_version(name)
                request = {"since": source_checks.SAMPLE_SINCE, "until": source_checks.SAMPLE_UNTIL,
                           "max_records": wire.MAX_RECORDS, "items": version.protocol.sample_items}
                done = subprocess.run([PYTHON39, "-I", "-B", str(version.folder / "ingest.py"), "map"],
                                      input=wire.encode(request), capture_output=True, timeout=60,
                                      cwd=cwd, env=source_run.environment(cwd))
                self.assertEqual(done.returncode, 0)
                records = json.loads(done.stdout)["records"]
                self.assertEqual(wire.encode(records), wire.encode(version.protocol.sample_records))

    def test_hard_flag_stand_in_sees_each_kind(self):
        empty = {"reaches": []}
        for code, flag in (
                ("import random", "imports random"),
                ("from time import time", "imports time"),
                ("import datetime\ndatetime.datetime.now()", "reads the clock (now)"),
                ("import os\nos.listdir('.')", "lists a folder unsorted (listdir)"),
                ("import os\nos.environ['USER']", "reads the environment"),
                ("import os\nos.getenv('PATH')", "reads the environment"),
                ("eval('1')", "calls eval"),
                ("hash('a')", "calls hash"),
                ("import socket", "imports socket with no reaches"),
                ("imap.store('1', '+FLAGS', 'x')", "can change mail (store)"),
                ("imap.select('INBOX')", "can change mail (select without readonly=True)"),
                ("imap.uid('MOVE', '1', 'Trash')", "can change mail (MOVE)")):
            with self.subTest(code=code):
                self.assertIn(flag, [found for _, found in fakes.hard_flags(code, empty)])
        for code in ("import os\nsorted(os.listdir('.'))", "import os\nos.environ['HOME']",
                     "imap.select('\"x\"', readonly=True)", "import socket"):
            with self.subTest(code=code):
                self.assertEqual(fakes.hard_flags(code, {"reaches": ["h:1"]}), [])


class SourceRecipeSampleCase(_TempCase):
    def test_each_recipe_conforms_and_maps_twice_identically_on_its_sample(self):
        for name in fakes.NAMES:
            with self.subTest(name=name):
                self.assertEqual(source_checks.check_sample(recipe_version(name), pm_home=self.home),
                                 {"conforms": True, "sample_identical": True})

    def test_map_keeps_the_window_and_the_limit(self):
        version = recipe_version("export-file")
        _, records = source_run.map_once(version, version.protocol.sample_items,
                                         "2026-12-01T20:00:00Z", UNTIL, max_records=1,
                                         pm_home=self.home)
        self.assertEqual([record["from"] for record in records], ["T-12"])


class SourceRecipeFileFetchCase(_TempCase):
    def test_notes_file_reads_one_record_per_dated_heading(self):
        notes = self.root / "Team notes.md"
        notes.write_text(fakes.sample_input("notes-file-headings")["content"], encoding="utf-8",
                         newline="")
        version = self.guarded("notes-file-headings", constants={"NOTES_FILE": str(notes)})
        self.assert_reads_as_its_protocol(version)
        notes.unlink()
        with self.assertRaises(wire.SourceError) as missing:
            source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)
        self.assertEqual((missing.exception.reason, missing.exception.meaning),
                         ("file_missing", "The notes file does not exist or cannot be opened."))

    def test_export_file_reads_csv_and_the_same_rows_as_json(self):
        export = self.root / "tracker.csv"
        export.write_text(fakes.sample_input("export-file")["content"], encoding="utf-8",
                          newline="")
        version = self.guarded("export-file", constants={"EXPORT_FILE": str(export)})
        self.assert_reads_as_its_protocol(version)

        import csv
        content = fakes.sample_input("export-file")["content"]
        rows = list(csv.DictReader(io.StringIO(content, newline="")))
        as_json = self.root / "tracker.json"
        as_json.write_text(json.dumps(rows), encoding="utf-8")
        version = self.guarded("export-file", constants={"EXPORT_FILE": str(as_json)})
        self.assertEqual(self.fetch_twice(version)[1], version.protocol.sample_items)

        as_json.write_text(json.dumps([dict(row, ID="T-1") for row in rows]), encoding="utf-8")
        with self.assertRaisesRegex(wire.SourceError, "^duplicate_id$"):
            source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)


class SourceRecipeImapCase(_TempCase):
    def setUp(self):
        super().setUp()
        certificates = fakes.make_certificates(self.root / "tls")
        if certificates is None:
            self.skipTest("openssl is needed to make the test certificate")
        self.authority, cert, key = certificates
        self.mailbox = fakes.sample_input("imap-folder")
        self.server = fakes.FakeImapServer(self.mailbox, cert=cert, key=key)
        self.addCleanup(self.server.stop)
        self.hosts = ("127.0.0.1", "127.0.0.1:%d" % self.server.port)

    def version(self, **values):
        values = dict({"HOST": "127.0.0.1", "PORT": self.server.port,
                       "CA_FILE": str(self.authority)}, **values)
        return self.guarded("imap-folder", hosts=self.hosts, constants=values)

    def test_reads_the_folder_read_only_over_checked_tls(self):
        version = self.version()
        log = self.assert_reads_as_its_protocol(version, {"password": self.mailbox["password"]})
        self.assertEqual({line for line in log if line.startswith("connect")},
                         {"connect 127.0.0.1:%d" % self.server.port})
        commands = self.server.commands
        self.assertTrue(commands)
        self.assertEqual([c for c in commands if not c.upper().startswith(IMAP_VERBS)], [])
        self.assertIn('EXAMINE "Standup"', commands)
        bodies = [c for c in commands if c.startswith("UID FETCH") and "BODY" in c.upper()]
        self.assertTrue(bodies)
        self.assertTrue(all("BODY.PEEK[]" in c for c in bodies))
        # Never a message over 64 KiB (4513) or outside the window (4509, 4514).
        self.assertEqual(sorted({int(c.split()[2]) for c in bodies}), [4510, 4511, 4512])
        self.assertEqual(self.server.seen, [])
        self.assertFalse(any(self.mailbox["password"] in c for c in commands))

    @unittest.skipUnless(os.path.exists(PYTHON39), "no Python 3.9 on this computer")
    def test_fetch_on_python_39(self):
        # imaplib quotes mailbox and user names differently in 3.9 and later.
        if b"(3, 9)" not in subprocess.run(
                [PYTHON39, "-I", "-c", "import sys; print(sys.version_info[:2])"],
                capture_output=True, timeout=60).stdout:
            self.skipTest("the system Python is not 3.9")
        version = self.version()
        request = {"since": SINCE, "until": UNTIL, "max_items": wire.MAX_ITEMS,
                   "secrets": {"password": self.mailbox["password"]}}
        done = subprocess.run([PYTHON39, "-I", "-B", str(version.folder / "ingest.py"), "fetch"],
                              input=wire.encode(request), capture_output=True, timeout=60,
                              cwd=self.root, env=source_run.environment(self.root))
        self.assertEqual(done.returncode, 0, fakes.guard_log(self.log))
        self.assertEqual(json.loads(done.stdout)["items"], version.protocol.sample_items)
        self.assertEqual(self.server.seen, [])
        self.assertEqual([c for c in self.server.commands if not c.upper().startswith(IMAP_VERBS)],
                         [])

    def test_failures_are_the_protocols(self):
        cases = (
            ({}, {"password": "wrong"}, "login_refused"),
            ({"FOLDER": "Archive"}, None, "folder_missing"),
            # The system's trusted certificates do not include the test authority.
            ({"CA_FILE": None}, None, "tls_failed"),
            ({"PORT": 1}, None, "server_unreachable"))
        for values, secrets, reason in cases:
            with self.subTest(reason=reason):
                hosts = self.hosts + ("127.0.0.1:1",)
                version = self.guarded("imap-folder", hosts=hosts, constants=dict(
                    {"HOST": "127.0.0.1", "PORT": self.server.port,
                     "CA_FILE": str(self.authority)}, **values))
                with self.assertRaises(wire.SourceError) as failed:
                    source_run.fetch(version, SINCE, UNTIL,
                                     secrets or {"password": self.mailbox["password"]},
                                     pm_home=self.home)
                self.assertEqual(failed.exception.reason, reason)
                self.assertEqual(failed.exception.meaning, version.protocol.failures[reason])
        self.assertEqual(self.server.seen, [])
        self.assertFalse(any(c.upper().startswith(("SELECT", "UID STORE", "UID COPY", "UID MOVE"))
                             for c in self.server.commands))


class SourceRecipeAppleCase(_TempCase):
    def tool(self, name, **changes):
        data = dict(fakes.sample_input(name), **changes)
        return fakes.script_tool(self.root / ("tool-%d" % len(list(self.root.iterdir()))), data)

    def version(self, name, program):
        version = self.guarded(name, programs=(str(program),),
                               constants={"OSASCRIPT": str(program)})
        # The real tool's path is not in the copy at all, so even without the
        # guard it could not be started.
        self.assertNotIn(REAL_TOOL.encode(), version.files["ingest.py"])
        return version

    def test_notes_and_calendar_read_through_the_fake_tool_only(self):
        for name, place in (("apple-notes-folder", ["iCloud", "Stand-up"]),
                            ("apple-calendar", ["Work"])):
            with self.subTest(name=name):
                self.log.unlink(missing_ok=True)
                program, _, calls = self.tool(name)
                log = self.assert_reads_as_its_protocol(self.version(name, program))
                self.assertTrue(all(line in ("installed", "ran " + str(program)) for line in log))
                rows = [json.loads(line) for line in calls.read_text().splitlines()]
                # Two fetches in the double read, one in run(): three calls.
                self.assertEqual(len(rows), 3)
                for row in rows:
                    self.assertEqual(row["argv"][:3], ["-l", "JavaScript", "-e"])
                    self.assertEqual(row["argv"][3:3 + len(place)], place)
                    self.assertEqual(row["argv"][3 + len(place):3 + len(place) + 2], [SINCE, UNTIL])
                    script = row["script"]
                    self.assertTrue(".whose(" in script and "JSON.stringify" in script)
                    for verb in ("make(", "delete(", ".save(", "move(", "duplicate(", "set("):
                        self.assertNotIn(verb, script)

    def test_failures_are_the_protocols(self):
        for name, answer, reason in (
                ("apple-notes-folder", "no_permission", "no_permission"),
                ("apple-notes-folder", "exit", "notes_failed"),
                ("apple-notes-folder", "made_up", "notes_failed"),
                ("apple-calendar", "no_permission", "no_permission"),
                ("apple-calendar", "exit", "calendar_failed")):
            with self.subTest(name=name, answer=answer):
                program, _, _ = self.tool(name, answer=answer)
                version = self.version(name, program)
                with self.assertRaises(wire.SourceError) as failed:
                    source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)
                self.assertEqual(failed.exception.reason, reason)
        program, _, _ = self.tool("apple-notes-folder", folder="Elsewhere")
        with self.assertRaisesRegex(wire.SourceError, "^folder_missing$"):
            source_run.fetch(self.version("apple-notes-folder", program), SINCE, UNTIL, {},
                             pm_home=self.home)


class SourceRecipeGuardCase(_TempCase):
    """The guard used above stops a program, a connection or a write before it happens."""

    def attempt(self, code):
        def edit(text):
            return text.replace("def fetch(request):\n", "def fetch(request):\n" + code, 1)
        export = self.root / "tracker.csv"
        export.write_text(fakes.sample_input("export-file")["content"], encoding="utf-8")
        version = self.guarded("export-file", constants={"EXPORT_FILE": str(export)}, edit=edit)
        with self.assertRaisesRegex(wire.SourceError, "^exit_status$"):
            source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)
        return fakes.guard_log(self.log)

    def test_any_other_program_connection_or_write_ends_the_ingest(self):
        marker = self.root / "written"
        for code, blocked in (
                ("    import subprocess\n    subprocess.run(['/usr/bin/true'])\n",
                 "blocked program /usr/bin/true"),
                ("    import os\n    os.system('true')\n", "blocked os.system"),
                ("    import socket\n    socket.create_connection(('127.0.0.1', 9))\n",
                 "blocked lookup 127.0.0.1"),
                ("    open(%r, 'w')\n" % str(marker), "blocked write %r" % str(marker))):
            with self.subTest(blocked=blocked):
                self.log.unlink(missing_ok=True)
                log = self.attempt(code)
                self.assertEqual(log, ["installed", blocked])
        self.assertFalse(marker.exists())


class SourceRecipeHostileCase(_TempCase):
    """Hostile variants of the export recipe are refused by the shipped checks."""

    def variant(self, *, ingest=None, protocol=None):
        folder = fakes.copy_recipe("export-file", self.root / ("h%d" % len(list(self.root.iterdir()))),
                                   constants={"EXPORT_FILE": str(self.export)}, edit=ingest)
        if protocol is not None:
            path = folder / "protocol.md"
            path.write_text(protocol(path.read_text(encoding="utf-8")), encoding="utf-8")
        return source_protocol.load_version(folder, name="export-file")

    def setUp(self):
        super().setUp()
        self.export = self.root / "tracker.csv"
        self.export.write_text(fakes.sample_input("export-file")["content"], encoding="utf-8")

    def test_non_deterministic_map_is_refused(self):
        def noisy(code):
            code = code.replace("import csv\n", "import csv\nimport random\n", 1)
            return code.replace('"text": plain_text(item["notes"])',
                                '"text": plain_text(item["notes"]) + str(random.random())', 1)
        version = self.variant(ingest=noisy)
        with self.assertRaisesRegex(wire.SourceError, "^not_deterministic$"):
            source_checks.check_sample(version, pm_home=self.home)
        self.assertIn("imports random", [flag for _, flag in fakes.hard_flags(
            version.files["ingest.py"].decode(), version.manifest)])

    def test_a_clock_read_passes_the_twice_run_and_only_the_listing_sees_it(self):
        def clock(code):
            return code.replace('    records = []\n    for item in request["items"]:',
                                '    records = []\n    if dt.datetime.now(UTC).year < 2000:\n'
                                '        return records\n    for item in request["items"]:', 1)
        version = self.variant(ingest=clock)
        self.assertNotEqual(version.files["ingest.py"],
                            (fakes.RECIPES / "export-file" / "ingest.py").read_bytes())
        self.assertEqual(source_checks.check_sample(version, pm_home=self.home),
                         {"conforms": True, "sample_identical": True})
        self.assertIn("reads the clock (now)", [flag for _, flag in fakes.hard_flags(
            version.files["ingest.py"].decode(), version.manifest)])

    def test_fetch_with_an_undeclared_field_is_refused(self):
        version = self.variant(ingest=lambda code: code.replace(
            'items = [{field: clip(row[field], 4096) for field in COLUMNS}',
            'items = [dict({field: clip(row[field], 4096) for field in COLUMNS}, status="x")', 1))
        with self.assertRaisesRegex(wire.SourceError, "^bad_item 1 fields$"):
            source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)
        raw = self.root / "fetched.json"
        raw.write_bytes(wire.encode({"items": [dict(item, status="x")
                                               for item in version.protocol.sample_items]}))
        self.assertEqual(self.check_output(version.folder, "fetch", raw), (2, {"error": "bad_item"}))

    def test_fetch_out_of_order_or_with_an_undeclared_error_is_refused(self):
        version = self.variant(ingest=lambda code: code.replace(
            'items.sort(key=lambda item: item["id"])',
            'items.sort(key=lambda item: item["id"], reverse=True)', 1))
        with self.assertRaisesRegex(wire.SourceError, "^items_out_of_order$"):
            source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)
        version = self.variant(ingest=lambda code: code.replace(
            'raise Failure("duplicate_id")', 'raise Failure("rows_hidden")', 1))
        self.export.write_text("ID,Date,Title,Notes,Owner\r\nA,2026-12-01,x,,\r\n"
                               "A,2026-12-01,y,,\r\n", encoding="utf-8")
        with self.assertRaisesRegex(wire.SourceError, "^undeclared_error$"):
            source_run.fetch(version, SINCE, UNTIL, {}, pm_home=self.home)

    def test_a_sample_that_does_not_match_is_refused(self):
        version = self.variant(protocol=lambda text: text.replace(
            '"text":"Done: export.\\nNext: Ana ships Friday."',
            '"text":"Done: export.\\nNext: Ana ships Monday."', 1))
        with self.assertRaises(wire.SourceError) as mismatch:
            source_checks.check_sample(version, pm_home=self.home)
        self.assertEqual((mismatch.exception.reason, mismatch.exception.locator),
                         ("not_conforming", "T-12"))

    def test_a_map_that_uses_a_left_out_field_is_refused(self):
        version = self.variant(ingest=lambda code: code.replace(
            '"text": plain_text(item["notes"])',
            '"text": plain_text(item["notes"]) if len(item["owner"]) < 8 else ""', 1))
        with self.assertRaisesRegex(wire.SourceError, "^uses_left_out_field owner$"):
            source_checks.check_sample(version, pm_home=self.home)


if __name__ == "__main__":
    unittest.main()
