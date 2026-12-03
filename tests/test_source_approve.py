"""Program source approval through the CLI and the source runtime."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from threading import Thread
from unittest import mock

from pmtool import cli, db, hosts, pm_gate, skill_commands, skill_runtime, skill_schedules
from pmtool import skills, source_approve, source_checks, source_protocol, source_run
from pmtool import source_secrets, source_versions, text_mask
from pmtool import source_records as wire
from pmtool import source_write_flow
from tests.test_hosts import ACTORS, Base
from tests.test_skill_sources_store import JOB, guard_keychain
from tests.test_source_protocol import INGEST, ITEM, MANIFEST, SINCE, UNTIL, write_version

NAME = "fixture"
SECRET = "fixture password 98123"
LOCATOR = "private-live-locator"
RECORD_TEXT = "Unique synthetic live source record."
LIVE = dict(ITEM, name=LOCATOR, body=RECORD_TEXT)
FIXED_WINDOW = (wire.instant(SINCE), wire.instant(UNTIL))


class SourceApprovalCLI(Base):
    def setUp(self):
        super().setUp()
        guard_keychain(self.addCleanup)
        db.upsert_project(self.conn, "another")
        hosts.claim(self.conn, "demo", self.actor("pm"))
        hosts.claim(self.conn, "another", self.actor("other"))
        self.draft = Path(self.tmp) / "draft"
        self.source_dir = source_versions.directory(self.conn) / NAME
        self.addCleanup(self.make_writable)
        window = mock.patch.object(source_approve, "_window", return_value=FIXED_WINDOW)
        window.start()
        self.addCleanup(window.stop)
        self.fixture = INGEST.replace("[ITEM]", repr([LIVE]))

    def make_writable(self):
        for folder in self.source_dir.glob("*"):
            if folder.is_dir() and not folder.is_symlink():
                folder.chmod(0o700)

    def command(self, who, *argv, terminal=False, as_json=True):
        out, err = io.StringIO(), io.StringIO()
        args = ["source", *argv, "-p", "demo"] + (["--json"] if as_json else [])
        with self.env(who, PM_SECRETS="keychain"), redirect_stdout(out), redirect_stderr(err), \
                mock.patch.object(out, "isatty", return_value=terminal), \
                mock.patch("sys.stdin.isatty", return_value=terminal):
            code = cli.main(args)
        return code, json.loads(out.getvalue()) if as_json else out.getvalue(), err.getvalue()

    def success(self, who, *argv, **kwargs):
        code, out, err = self.command(who, *argv, **kwargs)
        self.assertEqual(code, 0, (out, err))
        return out

    def refused(self, who, expected, *argv, **kwargs):
        code, out, err = self.command(who, *argv, **kwargs)
        self.assertEqual(code, 2, (out, err))
        self.assertIn(expected, out["error"])
        self.assertNotIn(RECORD_TEXT, json.dumps(out) + err)
        return out

    def draft_version(self, code=None, **manifest):
        write_version(self.draft, code=self.fixture if code is None else code,
                      manifest=dict(MANIFEST, **manifest))

    def propose(self, who="worker", code=None, **manifest):
        self.draft_version(code, **manifest)
        return self.success(who, "propose", NAME, "--from", str(self.draft))

    def approve(self, digest, who="pm", *args, **kwargs):
        return self.success(who, "approve", NAME, digest, *args, **kwargs)

    def rows(self):
        return self.conn.execute("SELECT * FROM skill_source_approvals ORDER BY id").fetchall()

    def assert_unpinned(self):
        self.assertEqual(self.rows(), [])
        self.assertFalse((self.source_dir / "approved").exists())

    def test_pm_approval_records_checks_flags_and_activity_without_a_question(self):
        code = self.fixture + "\nif False:\n    open('local.txt', 'w')\n"
        proposal = self.propose(code=code)
        flag, = [item for item in proposal["listing"] if item["level"] == "ack"]
        digest = proposal["digest"]
        self.assertEqual(digest, source_versions.read(self.conn, NAME, "proposed")[1])
        self.refused("pm", "Acknowledge flag %d: line %d can write, move or delete a file (open)." %
                     (flag["n"], flag["line"]), "approve", NAME, digest)
        self.assert_unpinned()
        self.refused("pm", "Use the review flag numbers.", "approve", NAME, digest,
                     "--ack", str(flag["n"]), "--ack", "100")
        out = self.approve(digest[7:19], "pm", "--ack", str(flag["n"]), terminal=True)
        self.assertNotIn("records", out)
        self.assertNotIn(LOCATOR, json.dumps(out))
        self.assertNotIn(RECORD_TEXT, json.dumps(out))
        approval, = self.rows()
        self.assertEqual((approval["approver"], approval["project"], approval["proposer_task"]),
                         ("pm", "demo", "t1"))
        self.assertEqual(json.loads(approval["acks_json"]),
                         [{key: flag[key] for key in ("n", "line", "flag")}])
        expected = dict(conforms=True, sample_identical=True, live_identical=True, items=1, records=1)
        self.assertEqual(out["checks"], expected)
        self.assertEqual(json.loads(approval["checks_json"]), expected)
        self.assertEqual(approval["digest"], digest)
        pinned = self.source_dir / "approved"
        self.assertEqual(stat.S_IMODE(pinned.stat().st_mode), 0o500)
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in pinned.iterdir()}, {0o400})
        self.assertEqual(self.events("skill_source_change")[-1],
                         ("skill_source_change", dict(action="approved", name=NAME,
                                                      digest=digest, approver="pm")))
        self.assertEqual(db.list_tasks(self.conn, "demo"), [])
        self.assertFalse(any("ask" in kind for kind, _ in self.events("%")))

    def test_interpreter_change_requires_a_new_live_twice_read(self):
        digest = self.propose()["digest"]
        self.approve(digest)
        status = self.success("user", "status", NAME)
        self.assertIn(sys.version.split()[0], status["approval"]["python_version"])
        self.assertEqual(self.rows()[0]["python_version"], status["approval"]["python_version"])
        with mock.patch.object(source_run, "interpreter_version", return_value="CPython 99.0.0"), \
                mock.patch.object(source_run, "fetch", wraps=source_run.fetch) as fetch:
            self.assertEqual(self.success("user", "status", NAME)["state"], "changed")
            self.refused("user", "fixture changed since it was approved.", "try", NAME, terminal=True)
            self.assertEqual(fetch.call_count, 0)
            self.approve(digest)
            self.assertEqual(fetch.call_count, 2)
            status = self.success("user", "status", NAME)
            self.assertEqual(status["state"], "ready")
            self.assertEqual(status["approval"]["python_version"], "CPython 99.0.0")
        self.assertEqual(len(self.rows()), 2)

    def test_author_fixtures_are_never_staged_or_included_in_the_digest(self):
        self.draft_version()
        fixtures = self.draft / "fixtures"
        fixtures.mkdir()
        (fixtures / "input.json").write_text("{}", encoding="utf-8")
        (fixtures / "test.py").write_text("raise SystemExit(72)", encoding="utf-8")
        digest = self.success("worker", "propose", NAME, "--from", str(self.draft))["digest"]
        (fixtures / "input.json").write_text("different", encoding="utf-8")
        self.assertEqual(self.success("worker", "propose", NAME, "--from", str(self.draft))["digest"],
                         digest)
        self.approve(digest)
        for label in ("proposed", "approved"):
            self.assertEqual({entry.name for entry in (self.source_dir / label).iterdir()},
                             {"ingest.py", "protocol.md", "source.json"})
        fixtures.rename(self.draft.parent / "fixtures")
        fixtures.symlink_to(self.draft.parent / "fixtures")
        self.refused("worker", "bad_protocol version files", "propose", NAME, "--from", str(self.draft))

    def test_visible_clock_read_passes_sample_and_is_blocked_by_real_listing(self):
        code = self.fixture.replace('import sys', 'import sys\nfrom datetime import datetime')
        code = code.replace('item["body"]', 'item["body"] if datetime.now().year >= 2000 else ""')
        self.draft_version(code)
        version = source_protocol.load_version(self.draft)
        self.assertTrue(source_checks.check_sample(version, pm_home=self.draft.parent)["conforms"])
        self.refused("worker", "can make the ingest nondeterministic (datetime.datetime.now)",
                     "propose", NAME, "--from", str(self.draft))
        self.assert_unpinned()

    def test_fetch_hash_order_is_nondeterministic_even_if_items_match(self):
        code = self.fixture.replace("import sys", "import sys\nimport string")
        code = code.replace('print(json.dumps({"items":',
                            'print("".join(" " * ord(ch) + "\t" for ch in set(string.ascii_letters))'
                            ' + json.dumps({"items":')
        digest = self.propose(code=code)["digest"]
        self.refused("pm", "not_deterministic", "approve", NAME, digest)
        self.assert_unpinned()

    def test_user_approval_and_try_have_terminal_only_records(self):
        proposal = self.propose(who="pm")
        self.refused("pm", pm_gate.SOURCE_APPROVE_ONLY_TEXT, "approve", NAME, proposal["digest"])
        self.assert_unpinned()
        out = self.approve(proposal["digest"], "user", terminal=True)
        self.assertEqual(out["records"][0]["text"], RECORD_TEXT)
        self.assertEqual(self.rows()[0]["approver"], "user")
        self.refused("user", "Use a terminal to try sources.", "try", NAME)
        self.refused("pm", pm_gate.SOURCE_TRY_ONLY_TEXT, "try", NAME, terminal=True)
        tried = self.success("user", "try", NAME, terminal=True)
        self.assertEqual(tried["records"], out["records"])
        status = self.success("user", "status", NAME)
        self.assertEqual(status["last_try"], tried["counts"])
        self.assertNotIn(RECORD_TEXT, json.dumps(status))
        self.success("pm", "pause", NAME)
        self.refused("user", NAME + " is paused.", "try", NAME, terminal=True)

    def test_other_agents_force_and_saved_job_cannot_approve(self):
        digest = self.propose()["digest"]
        sub = dict(ACTORS["pm"], PM_PARENT_SESSION="cc-pm-0001")
        worker = dict(ACTORS["worker"], PM_WORKER_TASK="other-task")
        self.refused("assistant", pm_gate.SOURCE_ASSISTANT_TEXT, "approve", NAME, digest)
        for who in ("worker", worker, "lead", "other", sub):
            with self.subTest(who=who):
                self.refused(who, pm_gate.SOURCE_APPROVE_ONLY_TEXT, "approve", NAME, digest)
        self.refused("user", "unrecognized arguments: --force", "approve", NAME, digest, "--force")
        self.refused("pm", pm_gate.SOURCE_APPROVE_ONLY_TEXT, "approve", NAME, digest, "--force-pm")
        self.refused({"PM_SOURCE_RUN": "1", "PM_AGENT": "1"},
                     "A source program cannot run pm commands.", "approve", NAME, digest)

        job = skills.add(self.conn, "demo", JOB, writer=text_mask.USER)["job"]
        token = "1" * 64
        now = db.now()
        runtime = dict(skill_runtime.RUNTIME_DEFAULTS,
                       token_hash=hashlib.sha256(token.encode()).hexdigest())
        with db.write_tx(self.conn):
            run_id = self.conn.execute(
                "INSERT INTO skill_runs(project,job_id,job_revision,state,segment,snapshot_json,"
                "runtime_json,started,updated) VALUES ('demo',?,1,'running',1,?,?,?,?)",
                (job["id"], skills.encode({"commands": ["skill done"]}), skills.encode(runtime),
                 now, now)).lastrowid
        actor = dict(PM_AGENT="1", PM_SKILL_RUN=str(run_id), PM_SKILL_SEGMENT="1", PM_SKILL_TOKEN=token)
        out = self.refused(actor, "source approve", "approve", NAME, digest)
        self.assertEqual(out["error"], skill_commands.DENIED % "source approve")
        self.assert_unpinned()

    def test_digest_mismatch_and_changes_to_the_proposal_are_refused(self):
        digest = self.propose()["digest"]
        for wrong in ("123", "z" * 12, "0" * 12):
            self.refused("pm", "Use the digest from the proposal." if wrong != "0" * 12
                         else NAME + " changed after it was read.", "approve", NAME, wrong)
        code = self.source_dir / "proposed" / "ingest.py"
        code.chmod(0o600)
        with code.open("a", encoding="utf-8") as stream:
            stream.write("# edited\n")
        self.refused("pm", NAME + " changed after it was read. Read it again.",
                     "approve", NAME, digest)
        self.assert_unpinned()

    def test_hard_flag_is_refused_at_proposal_and_again_at_approval(self):
        self.draft_version("import random\n" + self.fixture)
        self.refused("worker", "Approval blocked: line 2 can make the ingest nondeterministic (random).",
                     "propose", NAME, "--from", str(self.draft))
        approved_before = self.propose()
        # A proposal on disk and in SQLite from an earlier checker still has to pass.
        folder = self.source_dir / "proposed"
        path = folder / "ingest.py"
        path.chmod(0o600)
        path.write_text("import random\n" + path.read_text())
        _, digest = source_versions.read(self.conn, NAME, "proposed")
        self.assertNotEqual(digest, approved_before["digest"])
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_sources SET proposed_digest=?", (digest,))
        self.refused("pm", "Approval blocked:", "approve", NAME, digest, "--ack", "1")
        self.assert_unpinned()

    def test_protocol_sample_shape_conformance_and_left_out_refusals(self):
        for code, reason in (
                (self.fixture.replace('item["body"]', '"different"'), "not_conforming"),
                (self.fixture.replace('item["body"]', 'item["body"] * (item["ignored"] == 7)'),
                 "uses_left_out_field ignored")):
            self.draft_version(code)
            self.refused("worker", reason, "propose", NAME, "--from", str(self.draft))
        self.draft_version()
        protocol = self.draft / "protocol.md"
        protocol.write_text(protocol.read_text().replace("## Never", "# Never"))
        self.refused("worker", "bad_protocol headings", "propose", NAME, "--from", str(self.draft))
        self.draft_version()
        extra = self.draft / "extra"
        extra.touch()
        self.refused("worker", "bad_protocol version files", "propose", NAME, "--from", str(self.draft))
        extra.unlink()
        sidecar = self.draft / "sample.json"
        sidecar.write_bytes(wire.encode({"items": [LIVE]}))
        self.refused("worker", "bad_protocol sample.json", "propose", NAME, "--from", str(self.draft))
        sidecar.write_bytes(wire.encode({"items": [ITEM]}))
        self.success("worker", "propose", NAME, "--from", str(self.draft))
        self.assertFalse((self.source_dir / "proposed" / "sample.json").exists())
        self.assert_unpinned()

    def test_nondeterministic_sample_never_becomes_a_proposal(self):
        code = self.fixture.replace("import sys", "import os, sys")
        code = code.replace('item["body"]', 'str(os.getpid())')
        self.draft_version(code)
        self.refused("worker", "not_deterministic", "propose", NAME, "--from", str(self.draft))
        self.assertFalse((self.source_dir / "proposed").exists())
        self.assert_unpinned()

    def test_directory_changes_and_failed_publish_leave_no_approval(self):
        approved = self.propose()["digest"]
        self.approve(approved)
        revision = self.propose(code=self.fixture + "\n# Revision.")["digest"]
        with mock.patch.object(source_approve, "_record", side_effect=skills.Conflict("Fixture failure.")):
            self.refused("pm", "Fixture failure.", "approve", NAME, revision)
        self.assertEqual(source_versions.read(self.conn, NAME, "approved")[1], approved)
        self.assertEqual(len(self.rows()), 1)
        folder = self.source_dir / "approved"
        folder.chmod(0o700)
        code = folder / "ingest.py"
        code.unlink()
        code.symlink_to(self.draft / "ingest.py")
        status = self.success("user", "status", NAME)
        self.assertEqual(status["state"], "changed")
        self.refused("user", "fixture changed since it was approved.", "try", NAME, terminal=True)

    def test_approve_repeats_sample_even_for_a_stored_proposal(self):
        self.propose()
        code = self.source_dir / "proposed" / "ingest.py"
        code.chmod(0o600)
        code.write_text(code.read_text().replace('item["body"]', '"Different"'))
        _, changed = source_versions.read(self.conn, NAME, "proposed")
        with db.write_tx(self.conn):
            self.conn.execute("UPDATE skill_sources SET proposed_digest=?", (changed,))
        self.refused("pm", "not_conforming", "approve", NAME, changed)
        self.assert_unpinned()

    def test_missing_secret_then_file_backend_and_detected_secret_output(self):
        digest = self.propose(secrets=["password"])["digest"]
        rc, status, err = self.run_as("pm", "--json", "status")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(status)["source_proposals"],
                         [{"name": NAME, "digest": digest, "proposer_task": "t1"}])
        item, = source_write_flow.needs_items(self.conn, "demo")
        self.assertEqual(item["question"],
                         "Source fixture needs its secret password. "
                         "Run pm source secret fixture password in your terminal.")
        self.refused("pm", "fixture needs its secret password; ask the user to run "
                     "pm source secret fixture password.", "approve", NAME, digest)
        self.assertEqual(self.success("user", "status", NAME)["state"], "needs_secret")
        self.assert_unpinned()
        source_secrets.store(self.dbfile, NAME, "password", SECRET)
        self.assertEqual(source_write_flow.needs_items(self.conn, "demo"), [])
        out = self.approve(digest)
        self.assertNotIn(SECRET, json.dumps(out))
        rc, status, err = self.run_as("pm", "--json", "status")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("source_proposals", json.loads(status))
        leaker = self.fixture.replace(repr([LIVE]), '[dict(ITEM, body=request["secrets"]["password"])]')
        new = self.propose(code=leaker, secrets=["password"])["digest"]
        failure = self.refused("pm", "printed_secret", "approve", NAME, new)
        self.assertNotIn(SECRET, json.dumps(failure))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(source_versions.read(self.conn, NAME, "approved")[1], digest)
        self.success("user", "try", NAME, terminal=True)
        self.success("pm", "remove", NAME)
        self.assertFalse(source_secrets.status(self.dbfile, NAME, ["password"])["password"])
        for path in Path(self.tmp).rglob("*"):
            if path.is_file():
                self.assertNotIn(SECRET.encode(), path.read_bytes(), str(path))

    @contextmanager
    def fixture_http(self, bodies):
        requests = []

        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                index = len(requests)
                requests.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(wire.encode(dict(LIVE, body=bodies[min(index, len(bodies)-1)])))

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Fixture) as http:
            worker = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.02})
            worker.start()
            try:
                yield "http://127.0.0.1:%d" % http.server_port, requests
            finally:
                http.shutdown()
                worker.join(5)
                self.assertFalse(worker.is_alive())

    def test_third_live_read_distinguishes_changed_input_from_nondeterminism(self):
        for bodies, reason in (
                (["one", "two", "two"], "fixture's input changed between two reads. "
                 "Try again when it is quiet."),
                (["one", "two", "three"], "not_deterministic")):
            with self.subTest(bodies=bodies), self.fixture_http(bodies) as (url, requests):
                code = self.fixture.replace("import sys", "import sys\nimport urllib.request")
                code = code.replace("    print(json.dumps({\"items\":",
                                    "    item = json.load(urllib.request.urlopen(%r + "
                                    "request['since'] + '&until=' + request['until'], timeout=2))\n"
                                    "    print(json.dumps({\"items\":" % (url + "/?since=",))
                code = code.replace(repr([LIVE]), "[item]")
                digest = self.propose(code=code, reaches=[url.removeprefix("http://")])["digest"]
                self.assertEqual(requests, [])
                out = self.refused("pm", reason, "approve", NAME, digest)
                self.assertNotIn(LOCATOR, json.dumps(out))
                self.assertEqual(requests, ["/?since=" + SINCE + "&until=" + UNTIL] * 3)
                self.assert_unpinned()

    def test_malformed_live_output_is_refused_without_its_text(self):
        code = self.fixture.replace(repr([LIVE]), repr([dict(LIVE, extra=RECORD_TEXT)]))
        digest = self.propose(code=code)["digest"]
        self.refused("pm", "bad_item 1 fields", "approve", NAME, digest)
        self.assert_unpinned()

    def test_changed_approved_files_block_try_and_run_then_reapproval_marks_schedule_for_review(self):
        first = self.propose()["digest"]
        self.approve(first)
        source_id = self.success("user", "status", NAME)["id"]
        job = skills.add(self.conn, "demo", dict(JOB, source_ids=[source_id]), writer=text_mask.USER)["job"]
        with db.write_tx(self.conn):
            self.conn.execute(
                "INSERT INTO skill_schedules(job_id,revision,approved_job_revision,rule_json,"
                "state,next_due,updated) VALUES (?,1,1,?,'active',100,100)",
                (job["id"], skills.encode(dict(kind="interval", hours=4))))
        approved = self.source_dir / "approved"
        code = approved / "ingest.py"
        code.chmod(0o600)
        code.write_text(code.read_text() + "\n# Changed.")
        message = "fixture changed since it was approved. It needs a new approval."
        self.assertEqual(self.success("user", "list")["sources"][0]["state"], "changed")
        self.refused("user", message, "try", NAME, terminal=True)
        self.assertEqual(self.success("user", "status", NAME)["state"], "changed")
        with self.assertRaisesRegex(skills.Conflict, "needs a new approval"):
            skill_runtime.start(self.conn, "demo", job["slug"], job["revision"])
        revision = self.propose(code=self.fixture + "\n# New version.")["digest"]
        self.approve(revision)
        self.assertEqual(len(self.rows()), 2)
        edited = skills.show(self.conn, "demo", job["slug"])["job"]
        self.assertEqual((edited["revision"], edited["schedule"]["state"]), (2, "review"))
        self.assertEqual((edited["schedule"]["revision"], edited["schedule"]["next_due"]), (2, None))
        self.assertEqual(skill_schedules.REVIEW, "Saved job changed. Review it and resume its schedule.")
        self.assertEqual(self.success("user", "status", NAME)["state"], "ready")

    def test_try_folder_reads_fixture_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            note = folder / "fixture.md"
            note.write_text(RECORD_TEXT)
            stamp = datetime.fromisoformat(ITEM["at"].replace("Z", "+00:00")).timestamp()
            os.utime(note, (stamp, stamp))
            self.success("user", "add-folder", "folder", str(folder), "--content", "notes")
            out = self.success("user", "try", "folder", terminal=True)
            self.assertEqual(out["records"][0]["text"], RECORD_TEXT)
