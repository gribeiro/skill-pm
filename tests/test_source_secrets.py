"""Source secrets are by name, outside SQLite, and guarded on copied DBs."""
import contextlib
import ctypes
import ctypes.util
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, plugin_trust, secrets_store, source_run, source_secrets
from pmtool import source_records as wire
from tests.test_source_protocol import INGEST, MANIFEST, SINCE, UNTIL, write_version

SECRET = 'Synthetic ü password "12345"'


class SourceSecretCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.user = self.root / "home"
        self.database = self.root / "db" / "fixture.db"
        env = {k: v for k, v in os.environ.items() if k not in plugin_trust.AGENT_ENVS}
        env.update(HOME=str(self.user), PM_DB=str(self.database),
                   PM_HOME=str(self.root / "pmhome"), PM_SECRETS="keychain")
        environment = mock.patch.dict(os.environ, env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.folder = Path(env["PM_HOME"]) / "sources" / "fixture" / "proposed"
        self.manifest = dict(MANIFEST, secrets=["password"])
        write_version(self.folder, manifest=self.manifest)
        with contextlib.closing(db.connect(self.database)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS skill_sources"
                         " (id INTEGER PRIMARY KEY, name TEXT, kind TEXT, state TEXT)")
            self.add_source(conn)

    @staticmethod
    def add_source(conn):
        # The reader branch can run independently of the settings migration.
        fields = {row[1] for row in conn.execute("PRAGMA table_info(skill_sources)")}
        if "content" in fields:
            conn.execute("INSERT INTO skill_sources (name, kind, state, content, created)"
                         " VALUES ('fixture', 'program', 'proposed', 'other', ?)",
                         (db.now(),))
        else:
            conn.execute("INSERT INTO skill_sources (name, kind, state)"
                         " VALUES ('fixture', 'program', 'proposed')")
        conn.commit()

    @contextlib.contextmanager
    def refuse_native_keychain(self):
        def no_security(command, **kw):
            raise AssertionError("security subprocess invoked")

        with mock.patch.object(source_secrets.sys, "platform", "darwin"), \
                mock.patch.object(secrets_store.os, "access",
                                  side_effect=AssertionError("Keychain availability checked")), \
                mock.patch.object(secrets_store.subprocess, "run", side_effect=no_security), \
                mock.patch.object(ctypes.util, "find_library", side_effect=AssertionError("Security searched")), \
                mock.patch.object(ctypes, "CDLL", side_effect=AssertionError("Security loaded")), \
                mock.patch.object(ctypes, "PyDLL", side_effect=AssertionError("Security loaded")):
            yield

    def test_temp_and_copied_database_never_reach_keychain(self):
        default_db = self.user / ".skillpm" / "pm.db"
        default_db.parent.mkdir(parents=True)
        with contextlib.closing(db.connect(default_db)):
            pass
        copy = self.root / "copy" / "pm.db"
        copy.parent.mkdir()
        shutil.copyfile(default_db, copy)
        for path in (self.database, copy):
            with self.subTest(path=path.name), self.refuse_native_keychain():
                backend = source_secrets.get_backend(path)
                self.assertEqual(backend.backend_name, "file")
                self.assertEqual(source_secrets.status(path, "fixture", ["password"]),
                                 {"password": False})
                identifier = source_secrets.account("fixture", "password")
                self.assertEqual(identifier, "fixture/password")
                backend.set_key(identifier, SECRET)
                self.assertEqual(source_secrets.resolve(path, "fixture", ["password"]),
                                 {"password": SECRET})
                self.assertEqual(source_secrets.status(path, "other", ["password"]),
                                 {"password": False})
                stored = path.parent / "source-secrets.json"
                self.assertEqual(stat.S_IMODE(stored.stat().st_mode), 0o600)
                self.assertIn(identifier, json.loads(stored.read_text())["keys"])
                if path.exists():
                    self.assertNotIn(SECRET.encode(), path.read_bytes())
                source_secrets.remove(path, "fixture", ["password"])
                self.assertEqual(source_secrets.status(path, "fixture", ["password"]),
                                 {"password": False})

    def test_real_db_choice_with_injected_backend_only(self):
        with mock.patch.object(source_secrets.home, "is_default_db", return_value=True), \
                mock.patch.object(source_secrets.sys, "platform", "darwin"), \
                mock.patch.object(secrets_store.os, "access", return_value=True), \
                mock.patch.object(source_secrets, "_KeychainBackend") as injected:
            self.assertIs(source_secrets.get_backend(self.database), injected.return_value)
            injected.assert_called_once_with(service="skillpm-source")
            with mock.patch.dict(os.environ, {"PM_SECRETS": "file"}):
                self.assertEqual(source_secrets.get_backend(self.database).backend_name, "file")
        with self.assertRaisesRegex(ValueError, "database file"):
            source_secrets.get_backend(None)

    def call_cli(self, *args, terminal=True, agent=False):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"PM_AGENT": "1"} if agent else {}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(out, "isatty", return_value=terminal), \
                mock.patch("sys.stdin.isatty", return_value=terminal):
            result = cli.main(["--json", "source", "secret", "fixture", *args])
        return result, json.loads(out.getvalue()), err.getvalue()

    def test_terminal_set_remove_and_refusals(self):
        with mock.patch.object(source_secrets.getpass, "getpass", return_value=SECRET) as prompt:
            self.assertEqual(self.call_cli("password", terminal=False)[:2],
                             (2, {"error": source_secrets.TERMINAL_ONLY}))
            self.assertEqual(self.call_cli("password", agent=True)[:2],
                             (2, {"error": source_secrets.HUMAN_ONLY}))
            self.assertEqual(self.call_cli("absent")[:2],
                             (2, {"error": "That source does not declare this secret."}))
            prompt.assert_not_called()
            result, data, err = self.call_cli("password")
            self.assertEqual((result, data, err), (0, {"name": "fixture", "key": "password",
                                                       "set": True}, ""))
            prompt.assert_called_once_with("Source secret: ")
            self.assertEqual(source_secrets.resolve(self.database, "fixture", ["password"]),
                             {"password": SECRET})
            self.assertEqual(self.call_cli("password", "--remove")[:2],
                             (0, {"name": "fixture", "key": "password", "set": False}))
            self.assertEqual(prompt.call_count, 1)

    def test_removal_during_prompt_cannot_restore_a_secret(self):
        def remove_while_typing(_prompt):
            with contextlib.closing(db.connect(self.database)) as conn:
                conn.execute("UPDATE skill_sources SET state = 'removed' WHERE name = 'fixture'")
                conn.commit()
            return SECRET

        with mock.patch.object(source_secrets.getpass, "getpass", side_effect=remove_while_typing):
            self.assertEqual(self.call_cli("password")[:2], (2, {"error": "Unknown source."}))
        self.assertFalse((self.database.parent / "source-secrets.json").exists())

    def test_reusing_name_during_prompt_cannot_reuse_the_entered_secret(self):
        def replace_while_typing(_prompt):
            with contextlib.closing(db.connect(self.database)) as conn:
                conn.execute("UPDATE skill_sources SET state = 'removed' WHERE name = 'fixture'")
                self.add_source(conn)
            return SECRET

        with mock.patch.object(source_secrets.getpass, "getpass", side_effect=replace_while_typing):
            self.assertEqual(self.call_cli("password")[:2],
                             (2, {"error": "The source changed while entering its secret."}))
        self.assertFalse((self.database.parent / "source-secrets.json").exists())

    def test_secret_only_in_fetch_stdin(self):
        code = INGEST.replace('    print(json.dumps({"items": [ITEM]}))', '''
    import hashlib, os
    value = request["secrets"]["password"]
    assert hashlib.sha256(value.encode()).hexdigest() == %r
    assert all(value not in part for part in (*sys.argv, *os.environ.values()))
    print(json.dumps({"items": [ITEM]}))''' % hashlib.sha256(SECRET.encode()).hexdigest())
        code = code.replace("else:\n", 'else:\n    assert "secrets" not in request\n', 1)
        version = write_version(self.folder, code=code, manifest=self.manifest)
        result = source_run.run(version, SINCE, UNTIL, {"password": SECRET}, pm_home=self.root)
        self.assertEqual(len(result["records"]), 1)
        self.assertNotIn(SECRET.encode(), wire.encode(result))

    def test_literal_and_json_escaped_secret_output_is_refused(self):
        cases = (
            'sys.stderr.write(request["secrets"]["password"])\nsys.exit(1)',
            'print(json.dumps({"items": [dict(ITEM, body=request["secrets"]["password"])]}))',
            'print(json.dumps({"items": [dict(ITEM, body=request["secrets"]["password"])]}, '
            'ensure_ascii=False))',
        )
        for attempt in cases:
            code = 'import json, sys\nrequest = json.load(sys.stdin)\n' + attempt
            version = write_version(self.folder, code=code, manifest=self.manifest)
            with self.subTest(attempt=attempt), self.assertRaisesRegex(wire.SourceError, "^printed_secret$"):
                source_run.run(version, SINCE, UNTIL, {"password": SECRET}, pm_home=self.root)
