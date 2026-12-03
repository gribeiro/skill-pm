"""Source setup, grants, run revocation and credential containment."""

from contextlib import closing
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pmtool import db, hosts, project_rename, skill_runtime, skill_sources
from pmtool import skills, source_review, source_run, source_secrets, source_versions, text_mask
from pmtool.plugins import state as plugin_state
from tests.test_cli import CLITestCase
from tests.test_skills_store import add_run

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = {"id", "kind", "content", "name", "state", "approved_digest", "proposed_digest",
          "paused", "created", "removed", "approval", "checks", "last_try"}
JOB = {"slug": "review", "title": "Review", "instructions": "Read fixture notes.",
       "commands": ["skill done", "kb add"]}
PROTOCOL = "# Protocol\n\n## Input\nSynthetics in /fixture/declared.\n\n## How it is reached\nNo live access.\n"
CODE = "def map_items(items):\n    return []\n"


def folder(path, name="team-notes"):
    return {"name": name, "path": str(path), "content": "notes"}


def connect(conn, data):
    return skill_sources.add_folder(conn, data["name"], data["path"],
                                   content=data["content"])["source"]


def program(conn, name="fixture-program", *, code=CODE, secrets=(), approved=False):
    version = "approved" if approved else "proposed"
    path = source_versions.directory(conn) / name / version
    path.mkdir(parents=True)
    for key, text in (("ingest.py", code), ("protocol.md", PROTOCOL),
                      ("source.json", json.dumps(dict(name=name, content="other", reaches=[],
                                                       secrets=list(secrets))))):
        (path / key).write_text(text, encoding="utf-8")
    digest = plugin_state.digest(path)
    with db.write_tx(conn):
        source_id = conn.execute(
            "INSERT INTO skill_sources(kind,name,content,state,config_json,created,"
            + version + "_digest) VALUES ('program',?,'other',?,?,?,?)",
            (name, "ready" if approved else "proposed", json.dumps({"secrets": list(secrets)}),
             db.now(), digest)).lastrowid
        if approved:
            conn.execute(
                "INSERT INTO skill_source_approvals(source_id,digest,approver,project,proposer_task,"
                "acks_json,checks_json,python_version,created)"
                " VALUES (?,?,'pm','demo','source-writer','[]','{}',?,?)",
                (source_id, digest, source_run.interpreter_version(), "2026-12-03T14:02:00Z"))
        skill_sources._event(conn)
    return skill_sources.public(conn, skill_sources.by_name(conn, name))


def guard_keychain(add_cleanup):
    cdll, popen = ctypes.CDLL, subprocess.Popen
    attempts = []

    def load(path, *args, **kwargs):
        if "Security.framework" in str(path):
            attempts.append("framework")
            raise AssertionError("A test attempted to load Security.framework")
        return cdll(path, *args, **kwargs)

    def spawn(argv, *args, **kwargs):
        command = argv if isinstance(argv, str) else argv[0]
        if Path(command).name in ("security", "osascript"):
            attempts.append("system program")
            raise AssertionError("A test attempted to run a system access tool")
        return popen(argv, *args, **kwargs)

    for module, attr, side_effect in ((ctypes, "CDLL", load), (subprocess, "Popen", spawn)):
        patch = mock.patch.object(module, attr, side_effect=side_effect)
        patch.start()
        add_cleanup(patch.stop)
    def check():
        if attempts:
            raise AssertionError("System access attempted: %r" % attempts)
    add_cleanup(check)


class SourceReachListingCase(unittest.TestCase):
    def test_only_matching_reach_kinds_lift_network_and_program_flags(self):
        code = "import socket\nimport ssl\nfrom subprocess import run\nrun([])\nclient.connect(())\nos.execve()"
        for reaches, network, program in (
                ([], True, True), (["/tmp/export.csv"], True, True),
                (["Notes"], True, True), (["imap.example.com:993"], False, True),
                (["program:/tmp/fake-reader"], True, False),
                (["127.0.0.1:1993", "program:/tmp/fake-reader"], False, False)):
            with self.subTest(reaches=reaches):
                hard = {flag["line"] for flag in source_review.listing(code, PROTOCOL, reaches)
                        if flag["level"] == "hard"}
                self.assertEqual(hard, ({1, 2, 5} if network else set()) |
                                 ({3, 4, 6} if program else set()))


class SkillSourceStore(CLITestCase):
    def setUp(self):
        super().setUp()
        guard_keychain(self.addCleanup)
        env = mock.patch.dict(os.environ, {"PM_HOSTS": "0"})
        env.start()
        self.addCleanup(env.stop)
        for name in (*hosts.SKILL_MARKERS, "PM_AGENT", "CLAUDECODE", "CODEX_THREAD_ID",
                     "PM_ROADMAP", "PM_INSIGHTS", "PM_SQUAD", "PM_REQUEST"):
            os.environ.pop(name, None)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        for project in ("alpha", "beta"):
            db.upsert_project(self.conn, project)
        notes = tempfile.TemporaryDirectory()
        self.addCleanup(notes.cleanup)
        self.notes = Path(notes.name).resolve()

    def add(self, **fields):
        return skills.add(self.conn, "alpha", dict(JOB, **fields), writer=text_mask.USER)["job"]

    def edit(self, job, **changes):
        return skills.edit(self.conn, "alpha", job["slug"],
                           {"revision": job["revision"], "changes": changes},
                           writer=text_mask.USER)["job"]

    def test_schema_23_upgrade_keeps_jobs_and_runs(self):
        path = Path(self.tmp) / "previous.db"
        with mock.patch.object(db, "MIGRATIONS", db.MIGRATIONS[:23]):
            with closing(db.connect(path)) as previous:
                db.upsert_project(previous, "before")
                now = db.now()
                old_job = previous.execute(
                    "INSERT INTO skill_jobs (project,slug,title,description,instructions,"
                    " commands_json,read_folders_json,write_folders_json,max_minutes,revision,"
                    " created,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("before", "review", "Old review", "", "Read tasks", "[]", "[]", "[]",
                     10, 1, now, now)).lastrowid
                previous.commit()
                old_run = add_run(previous, {"id": old_job, "project": "before", "revision": 1},
                                  "succeeded")
        with closing(db.connect(path)) as migrated:
            self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], 26)
            job = skills.show(migrated, "before", "review")["job"]
            self.assertEqual((job["id"], job["revision"], job["source_ids"]), (old_job, 1, []))
            self.assertEqual(migrated.execute("SELECT state FROM skill_runs WHERE id=?", (old_run,)
                                              ).fetchone()[0], "succeeded")
            self.assertEqual(list(migrated.execute("PRAGMA foreign_key_check")), [])
            self.assertEqual(skill_sources.list_sources(migrated), {"sources": []})

    def test_cli_shapes(self):
        self.assertEqual(self.j("source", "list"), {"sources": []})
        proc = subprocess.run([sys.executable, str(ROOT / "bin/pm"), "--json",
                               "source", "add-folder", "team-notes", str(self.notes),
                               "--content", "notes"], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        source = json.loads(proc.stdout)["source"]
        self.assertEqual(set(source), PUBLIC)
        self.assertEqual(self.j("source", "list"), {"sources": [source]})
        self.assertEqual(self.j("source", "status", "team-notes"), dict(source, secrets={}))
        shown = self.j("source", "show", "team-notes")
        self.assertEqual(set(shown), {"protocol", "checks", "listing", "digest", "code"})
        self.assertIn(str(self.notes), shown["protocol"])
        self.assertTrue(self.j("source", "pause", "team-notes")["source"]["paused"])
        self.assertFalse(self.j("source", "resume", "team-notes")["source"]["paused"])
        self.assertEqual(self.j("source", "remove", "team-notes")["source"]["state"], "removed")
        self.assertEqual(self.j("source", "list"), {"sources": []})
        again = connect(self.conn, folder(self.notes))
        self.assertNotEqual(again["id"], source["id"])

    def test_folder_validation_and_identity(self):
        source = connect(self.conn, folder(self.notes))
        row = skill_sources.by_name(self.conn, source["name"])
        st = self.notes.stat()
        self.assertEqual(json.loads(row["config_json"]),
                         {"device": st.st_dev, "inode": st.st_ino, "root": str(self.notes)})
        for name, path, content in (("Has spaces", self.notes, "notes"),
                                    ("bad", "relative/path", "notes"),
                                    ("bad", self.notes, "imap")):
            with self.subTest(name=name, path=path, content=content):
                with self.assertRaises(skills.Invalid):
                    skill_sources.add_folder(self.conn, name, str(path), content=content)
        with self.assertRaises(skills.Conflict):
            connect(self.conn, folder(self.notes))
        (self.notes / "link").symlink_to(self.notes)
        with self.assertRaises(skills.Invalid):
            connect(self.conn, folder(self.notes / "link", "link"))

    def test_grants_revision_project_copy_and_delete(self):
        two = [connect(self.conn, folder(self.notes, name))["id"] for name in ("a", "b")]
        pending = program(self.conn)["id"]
        job = self.add()
        self.assertEqual(job["source_ids"], [])
        with self.assertRaises(skills.Conflict):
            self.edit(job, source_ids=[pending])
        with self.assertRaises(skills.Invalid):
            self.edit(job, source_ids=[True])
        with self.assertRaises(skills.Invalid):
            self.edit(job, source_ids=[two[0], two[0]])
        with self.assertRaises(skills.Invalid):
            self.edit(job, source_ids=two, read_folders=["docs"])
        with self.assertRaises(skills.Invalid):
            self.edit(job, source_ids=two, commands=["skill ask", "skill done"])
        granted = self.edit(job, source_ids=two[::-1])
        self.assertEqual(granted["source_ids"], two)
        self.assertEqual(granted["revision"], 2)
        self.assertEqual(self.edit(granted, source_ids=two)["revision"], 2)
        with self.assertRaisesRegex(skills.Conflict, skills.STALE):
            self.edit(job, source_ids=[])
        with self.assertRaises(KeyError):
            skills.show(self.conn, "beta", job["slug"])
        clone = skills.copy(self.conn, "alpha", job["slug"], {"slug": "copy"},
                            writer=text_mask.USER)["job"]
        self.assertEqual(clone["source_ids"], [])
        with mock.patch.object(skill_runtime, "preflight_runner") as runner:
            with self.assertRaisesRegex(skills.Conflict, skill_sources.PROFILE_UNAVAILABLE):
                skill_runtime.start(self.conn, "alpha", "review", 2)
            runner.assert_not_called()
        project_rename.rename_rows(self.conn, "alpha", "renamed")
        self.assertEqual(skills.show(self.conn, "renamed", "review")["job"]["source_ids"], two)
        deleted = skills.delete(self.conn, "renamed", "review", 2)["job"]
        self.assertEqual(deleted["source_ids"], [])
        job = skills.add(self.conn, "beta", dict(JOB, source_ids=two),
                         writer=text_mask.USER)["job"]
        self.conn.execute("DELETE FROM projects WHERE name='beta'")
        self.conn.commit()
        self.assertEqual(skill_sources.grants(self.conn, "beta", job["id"]), [])

    def test_pause_and_remove_revoke_before_stop(self):
        source = connect(self.conn, folder(self.notes))
        job = self.add(source_ids=[source["id"]])
        for operation in (skill_sources.pause, skill_sources.remove):
            run = add_run(self.conn, job, "running")
            self.conn.execute("UPDATE skill_runs SET runtime_json = ? WHERE id = ?",
                              ('{"token_hash":"old-digest"}', run))
            self.conn.commit()

            def after_commit(conn, project, run_id):
                with closing(db.connect(self.dbfile)) as other:
                    row = other.execute("SELECT * FROM skill_runs WHERE id=?", (run_id,)).fetchone()
                    self.assertEqual((row["project"], row["state"]), (project, "stopping"))
                    self.assertIsNone(skill_runtime.runtime(row)["token_hash"])
                    other.execute("UPDATE skill_runs SET state='stopped' WHERE id=?", (run_id,))
                    other.commit()

            with mock.patch.object(skill_runtime, "stop", side_effect=after_commit) as stop:
                self.assertEqual(operation(self.conn, source["name"])["stops_requested"], 1)
            stop.assert_called_once_with(self.conn, "alpha", run)
            if operation is skill_sources.pause:
                with self.assertRaisesRegex(skills.Conflict, "team-notes is paused."):
                    skill_runtime.start(self.conn, "alpha", "review", 1)
                skill_sources.resume(self.conn, source["name"])
        self.assertEqual(skill_sources.remove(self.conn, source["name"])["stops_requested"], 0)
        with self.assertRaises(skills.Conflict):
            self.edit(job, source_ids=[source["id"]])

    def test_program_review_and_version_refusals(self):
        code = ("import os as system\nfrom random import randint as pick\n"
                "import subprocess as p\np.run(['fixture-command'])\n"
                "system.getenv('DATABASE')\nmail.select('Inbox')\n"
                "mail.uid('STORE', 1, 'x')\nsystem.listdir('.')\n"
                "sorted(system.listdir('.'))\nopen('/fixture/declared')\n"
                "open('/fixture/outside', 'w')\neval('1')\n")
        source = program(self.conn, code=code)
        shown = self.j("source", "show", source["name"], "--proposed")
        self.assertEqual((shown["digest"], shown["protocol"], shown["code"]),
                         (source["proposed_digest"], PROTOCOL, code))
        rows = shown["listing"]
        self.assertEqual(rows, source_review.listing(code, PROTOCOL, []))
        self.assertEqual([row["n"] for row in rows], list(range(1, len(rows) + 1)))
        self.assertEqual({row["line"] for row in rows if row["level"] == "hard"},
                         {2, 3, 4, 5, 6, 7, 8, 12})
        self.assertEqual({row["line"] for row in rows if row["level"] == "ack"}, {4, 11})
        status = self.j("source", "status", source["name"])
        self.assertEqual(status, dict(source, secrets={}))
        version = source_versions.directory(self.conn) / source["name"] / "proposed"
        with (version / "ingest.py").open("a") as stream:
            stream.write("# changed\n")
        self.assertEqual(self.j("source", "status", source["name"])["state"], "changed")
        with self.assertRaises(skills.Conflict):
            skill_sources.show(self.conn, source["name"])
        (version / "ingest.py").unlink()
        (version / "ingest.py").symlink_to(version / "protocol.md")
        with self.assertRaises(skills.Conflict):
            skill_sources.show(self.conn, source["name"])

    def test_copied_database_removal_and_planted_secret(self):
        token = "sk-proj-" + "ZX21" * 18
        source = program(self.conn, secrets=("password",), approved=True)
        before = self.add()
        run = add_run(self.conn, before, "succeeded")
        copy = Path(self.tmp) / "copy" / "copy.db"
        copy.parent.mkdir()
        with closing(db.connect(copy)) as replica:
            self.conn.backup(replica)
            shutil.copytree(source_versions.directory(self.conn), source_versions.directory(replica))
        filename = copy.parent / "source-secrets.json"
        store = source_secrets.get_backend(copy)
        original = source_secrets.get_backend(self.dbfile)
        account = source_secrets.account(source["name"], "password")
        with mock.patch.dict(os.environ, {"PM_DB": str(copy), "PM_SECRETS": "keychain"}):
            self.assertEqual(self.j("source", "status", source["name"])["state"], "needs_secret")
        for backend in (store, original):
            backend.set_key(account, token)
            backend.set_key("another-source/password", "fixture-key")

        with mock.patch.dict(os.environ, {"PM_DB": str(copy), "PM_SECRETS": "keychain"}):
            overview = self.j("source", "status", source["name"])
            self.assertEqual(overview["secrets"], {"password": True})
            self.assertEqual(overview["approval"]["approver"], "pm")
            result = self.j("skill", "result", str(run), "-p", "alpha")
            removed = self.j("source", "remove", source["name"])
            log = self.j("log", "-p", "alpha")
        self.assertFalse(store.has_key(account))
        self.assertTrue(store.has_key("another-source/password"))
        self.assertTrue(original.has_key(account))
        self.assertEqual(removed["source"]["state"], "removed")
        self.assertEqual(filename.stat().st_mode & 0o777, 0o600)
        for out in (overview, result, removed, log):
            self.assertNotIn(token, json.dumps(out))
        for path in Path(self.tmp).rglob("*"):
            if path.is_file() and not path.name.startswith("source-secrets.json"):
                self.assertNotIn(token.encode(), path.read_bytes(), str(path))
