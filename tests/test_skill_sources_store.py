"""Source setup, grants, run revocation and credential containment."""

from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import pmtool
from pmtool import db, hosts, project_rename, skill_runtime, skill_sources
from pmtool import skills, source_keychain, text_mask
from tests.test_cli import CLITestCase
from tests.test_skills_store import add_run

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = {"id", "kind", "content_kind", "name", "state", "created", "checked", "disconnected"}
MAIL = {"kind": "imap", "name": "Team mail",
        "config": {"host": "mail.example.test", "account": "fixture", "mailbox": "INBOX"}}
JOB = {"slug": "review", "title": "Review", "instructions": "Read fixture notes.",
       "commands": ["skill done", "kb add"]}


def folder(path, name="Team notes"):
    return {"kind": "folder", "name": name, "config": {"root": str(path)}}


def connect(conn, data):
    return skill_sources.connect(conn, data, writer=text_mask.USER)["source"]


def fake_reader(**methods):
    return mock.patch.object(pmtool, "source_readers", types.SimpleNamespace(**methods), create=True)


class SkillSourceStore(CLITestCase):
    def setUp(self):
        super().setUp()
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

    def file(self, value):
        path = Path(self.tmp) / "source.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return str(path)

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
            self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], 24)
            job = skills.show(migrated, "before", "review")["job"]
            self.assertEqual((job["id"], job["revision"], job["source_ids"]), (old_job, 1, []))
            self.assertEqual(migrated.execute("SELECT state FROM skill_runs WHERE id=?", (old_run,)
                                              ).fetchone()[0], "succeeded")
            self.assertEqual(list(migrated.execute("PRAGMA foreign_key_check")), [])
            self.assertEqual(skill_sources.list_sources(migrated), {"sources": []})

    def test_cli_shapes_and_foreground_checks(self):
        self.assertEqual(self.j("source", "list"), {"sources": []})
        path = self.file(folder(self.notes))
        proc = subprocess.run([sys.executable, str(ROOT / "bin/pm"), "--json",
                               "source", "connect", "--file", path],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        source = json.loads(proc.stdout)["source"]
        self.assertEqual(set(source), PUBLIC)
        self.assertEqual(source["state"], "ready")
        self.assertEqual(self.j("source", "list"), {"sources": [source]})
        source_id = str(source["id"])
        self.assertEqual(self.j("source", "check", source_id)["source"]["state"], "ready")
        apple = connect(self.conn, {"kind": "apple_notes", "name": "Synthetic Apple notes",
                                    "config": {"container_id": "fixture"}})
        checker = mock.Mock(return_value="needs_access")
        targets = [{"id": "fixture", "name": "Synthetic", "extra": "omit"}]
        with fake_reader(check=checker, targets=lambda kind: targets):
            self.assertEqual(self.j("source", "targets", "apple_notes"),
                             {"targets": [{"id": "fixture", "name": "Synthetic"}]})
            self.assertEqual(self.j("source", "check", str(apple["id"]))["source"]["state"],
                             "needs_access")
        checker.assert_called_once_with("apple_notes", {"container_id": "fixture"},
                                        source_id=apple["id"], foreground=True)
        out = self.j("source", "disconnect", source_id)
        self.assertEqual(set(out), {"source", "stops_requested", "credential_removed"})
        self.assertIsNone(out["credential_removed"])
        self.assertEqual(out["source"]["state"], "disconnected")
        unknown, _ = self.pm_fail("--json", "source", "check", "99")
        self.assertEqual(json.loads(unknown), {"error": "Unknown source."})

    def test_folder_identity_duplicate_and_capacity(self):
        original = connect(self.conn, folder(self.notes))
        with self.assertRaisesRegex(skills.Conflict, "already uses"):
            connect(self.conn, folder(self.notes, "TEAM NOTES"))
        root = self.notes / "scoped"
        root.mkdir()
        source = connect(self.conn, folder(root, "Scoped"))
        root.rename(self.notes / "old")
        root.mkdir()
        check = skill_sources.check(self.conn, source["id"])["source"]
        self.assertEqual(check["state"], "unavailable")
        link = self.notes / "alias"
        link.symlink_to(root, target_is_directory=True)
        with self.assertRaises(skills.Invalid):
            connect(self.conn, folder(link, "Alias"))
        with self.assertRaises(skills.Invalid):
            connect(self.conn, dict(MAIL, config=dict(MAIL["config"], password="fixture")))
        for index in range(30):
            connect(self.conn, dict(MAIL, name="Fixture %d" % index))
        with self.assertRaisesRegex(skills.Conflict, "32 sources"):
            connect(self.conn, dict(MAIL, name="One too many"))
        skill_sources.disconnect(self.conn, original["id"])
        new = connect(self.conn, folder(self.notes))
        self.assertGreater(new["id"], source["id"])
        self.assertIsNone(self.conn.execute("SELECT config_json FROM skill_sources WHERE id=?",
                                            (original["id"],)).fetchone()[0])

    def test_grants_revision_project_copy_and_delete(self):
        two = [connect(self.conn, folder(self.notes, name))["id"] for name in ("A", "B")]
        pending = connect(self.conn, MAIL)["id"]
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

    def test_lost_access_and_disconnect_revoke_before_stop(self):
        source = connect(self.conn, folder(self.notes))
        source_id = source["id"]
        job = self.add(source_ids=[source_id])
        with mock.patch.object(skill_sources, "_check_reader", return_value="needs_access"):
            skill_sources.check(self.conn, source_id)
        self.assertEqual(self.edit(job, source_ids=[source_id])["revision"], 1)
        with self.assertRaisesRegex(skills.Conflict, skill_sources.access_message(source["name"])):
            skill_runtime.start(self.conn, "alpha", "review", 1)
        run = add_run(self.conn, job, "running")
        self.conn.execute("UPDATE skill_runs SET runtime_json = ? WHERE id = ?",
                          ('{"token_hash":"old-digest"}', run))
        self.conn.commit()

        def after_commit(conn, project, run_id):
            with closing(db.connect(self.dbfile)) as other:
                row = other.execute("SELECT * FROM skill_runs WHERE id=?", (run_id,)).fetchone()
                self.assertEqual((row["project"], row["state"]), (project, "stopping"))
                self.assertIsNone(skill_runtime.runtime(row)["token_hash"])
                self.assertEqual(skills.show(other, project, "review")["job"]["sources"][0]["state"],
                                 "disconnected")

        with mock.patch.object(skill_runtime, "stop", side_effect=after_commit) as stop:
            out = skill_sources.disconnect(self.conn, source_id)
        stop.assert_called_once_with(self.conn, "alpha", run)
        self.assertEqual(out["stops_requested"], 1)
        self.assertEqual(skill_sources.disconnect(self.conn, source_id)["stops_requested"], 0)
        with self.assertRaises(skills.Conflict):
            self.edit(job, source_ids=[source_id])

    def test_planted_password_never_reaches_database_logs_or_results(self):
        token = "sk-proj-" + "ZX21" * 18
        fake = Path(self.tmp) / "fake-keychain"
        result = Path(self.tmp) / "results.json"
        logs = Path(self.tmp) / "terminal.log"
        source = connect(self.conn, MAIL)
        source_id = str(source["id"])
        terminal_logs = []

        def terminal(*argv, structured=True):
            flags = ("--json",) if structured else ()
            code, stdout, stderr = self.run_pm(*flags, *argv)
            self.assertEqual(code, 0, stderr)
            terminal_logs.append(stderr)
            return json.loads(stdout) if structured else stdout

        def replace(key, password):
            self.assertEqual(key, int(source_id))
            fake.write_text(password, encoding="utf-8")

        with (mock.patch("sys.stdin.isatty", return_value=True),
              mock.patch("getpass.getpass", return_value=token),
              mock.patch.object(source_keychain, "replace", side_effect=replace)):
            printed = terminal("source", "set-password", source_id, structured=False)
            self.assertEqual(printed, "Check access to Team mail.\n")
            response = terminal("source", "set-password", source_id)
        self.assertEqual(fake.read_text(), token)
        self.assertEqual(response["source"]["state"], "unchecked")
        with fake_reader(check=mock.Mock(side_effect=OSError(token))):
            checked = terminal("source", "check", source_id)
        self.assertEqual(checked["source"]["state"], "unavailable")
        with mock.patch.object(source_keychain, "remove", side_effect=[OSError(token), True]):
            failed = terminal("source", "disconnect", source_id)
            retry = terminal("source", "disconnect", source_id)
        self.assertIs(failed["credential_removed"], False)
        self.assertIs(retry["credential_removed"], True)
        job = self.add()
        run = add_run(self.conn, job, "succeeded")
        self.conn.execute("UPDATE skill_runs SET snapshot_json=?,result_json=? WHERE id=?",
                          (skills.encode(dict(slug=job["slug"], title=job["title"])),
                           skills.encode(dict(summary="Read fixture notes.", detail="")), run))
        self.conn.commit()
        public_result = terminal("-p", "alpha", "skill", "result", str(run))
        result.write_text(json.dumps([response, checked, failed, retry, public_result,
                                      db.list_events(self.conn)]), encoding="utf-8")
        event_log = terminal("-p", "alpha", "log", structured=False)
        logs.write_text(printed + event_log + "".join(terminal_logs), encoding="utf-8")
        paths = [*Path(self.tmp).glob("pm.db*"), result, logs]
        for path in paths:
            if path.is_file():
                self.assertNotIn(token.encode(), path.read_bytes(), path.name)

    def test_role_refusals_precede_management(self):
        for env in ({"PM_AGENT": "1"}, {"PM_SKILL_SEGMENT": "1"},
                    {"PM_AGENT": "1", hosts.ROADMAP_ENV: "1"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                for command in (("list",), ("targets", "apple_calendar")):
                    code, out, err = self.run_pm("--json", "source", *command)
                    self.assertEqual(code, 2, out + err)
                    self.assertIn("error", json.loads(out))
