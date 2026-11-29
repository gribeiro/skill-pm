"""The worker-model registry: secret store backends, ``pm model``, the
``/api/models`` routes, ``pm model test`` against a stub provider, and the
rule that no output ever contains a key.

Never touches the real Keychain (the keychain backend runs against a fake
``security`` script) and never calls a real provider (stub HTTP servers on
port 0).
"""

import contextlib
import http.client
import http.server
import io
import json
import os
import socket
import stat
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock

from pmtool import (cli, db, model_registry, models, secrets_store, server,
                    squads)

# Distinctive, never a real key.
PLANTED = "sk-PLANTED-zq7Xk2Lr9Vw4Tn8Ym3Hb6Fd1Gc5Jp0Qs-ENDKEY"


def safe(text):
    """``text`` for an assertion message, with any key redacted."""
    return secrets_store.redact(str(text), PLANTED)


# ---------------------------------------------------------------- stubs

class StubProvider(http.server.ThreadingHTTPServer):
    """A provider stub on 127.0.0.1:0. ``mode``: ok, 401 (echoes the key it
    got), slow (sleeps), redirect (to another host), notjson."""

    daemon_threads = True

    def __init__(self, mode="ok", ids=("gpt-test",)):
        self.mode = mode
        self.ids = list(ids)
        self.requests = []
        super().__init__(("127.0.0.1", 0), _StubHandler)
        self.base = "http://127.0.0.1:%d/v1" % self.server_address[1]
        self.thread = threading.Thread(target=self.serve_forever,
                                       args=(0.05,), daemon=True)
        self.thread.start()

    def stop(self):
        self.shutdown()
        self.server_close()
        self.thread.join(5)


class _StubHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        srv = self.server
        srv.requests.append({"path": self.path,
                             "headers": dict(self.headers.items())})
        auth = (self.headers.get("Authorization") or
                self.headers.get("x-api-key") or "")
        if srv.mode == "slow":
            time.sleep(1.5)
        if srv.mode == "401":
            body = json.dumps({"error": {"message": "Incorrect API key "
                                         "provided: %s." % auth}})
            self._send(401, body)
        elif srv.mode == "401raw":
            self._send(401, "bad key %s" % auth, "text/plain")
        elif srv.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://localhost:9/steal")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif srv.mode == "notjson":
            self._send(200, "<html>%s</html>" % auth, "text/html")
        else:
            self._send(200, json.dumps({"object": "list", "data": [
                {"id": i, "object": "model"} for i in srv.ids]}))

    def _send(self, status, body, ctype="application/json"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass


FAKE_SECURITY = textwrap.dedent('''\
    #!%(python)s
    # A stand-in for /usr/bin/security: items in a JSON file, every argv
    # and stdin logged, so tests can check what a real call would expose.
    import json, os, shlex, sys
    state = os.environ["FAKE_SECURITY_STATE"]
    log = os.environ["FAKE_SECURITY_LOG"]
    def load():
        try:
            with open(state) as f:
                return json.load(f)
        except FileNotFoundError:
            return {}
    def save(d):
        with open(state, "w") as f:
            json.dump(d, f)
    def opts(args):
        out, i = {}, 0
        while i < len(args):
            a = args[i]
            if a == "-U" or (a == "-w" and i == len(args) - 1):
                out[a] = True; i += 1
            else:
                out[a] = args[i + 1]; i += 2
        return out
    def run(args):
        cmd, o = args[0], opts(args[1:])
        d = load()
        ident = "%%s/%%s" %% (o.get("-s"), o.get("-a"))
        if cmd == "add-generic-password":
            if ident in d and not o.get("-U"):
                return 45
            d[ident] = o["-w"]; save(d); return 0
        if cmd == "find-generic-password":
            if ident not in d:
                sys.stderr.write("security: The specified item could not "
                                 "be found in the keychain.\\n")
                return 44
            if "-w" in args:
                sys.stdout.write(d[ident] + "\\n")
            else:
                sys.stdout.write('keychain: "x"\\nattributes: ...\\n')
            return 0
        if cmd == "delete-generic-password":
            if ident not in d:
                return 44
            del d[ident]; save(d); return 0
        return 1
    with open(log, "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:]}) + "\\n")
    if sys.argv[1:] == ["-i"]:
        for line in sys.stdin:
            rc = run(shlex.split(line))
            if rc:
                sys.stderr.write("%%s: returned %%d\\n" %% (
                    shlex.split(line)[0], rc))
        sys.exit(0)
    sys.exit(run(sys.argv[1:]))
''')


class TempDBCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = os.path.realpath(self._tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile})
        env.start()
        self.addCleanup(env.stop)
        for var in ("PM_SECRETS", "PM_TEST_KEY"):
            os.environ.pop(var, None)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        self.secrets = os.path.join(self.tmp, "secrets.json")

    def assertKey(self, got, want=PLANTED):
        """Like assertEqual, but a failure never prints either key."""
        self.assertTrue(got == want, "key mismatch (got %s)" % (
            "None" if got is None else "%d characters" % len(got)))

    def stub(self, mode="ok", ids=("gpt-test",)):
        s = StubProvider(mode, ids)
        self.addCleanup(s.stop)
        return s


# ---------------------------------------------------------------- store

class TestFileBackend(TempDBCase):
    def test_default_for_temp_db_is_file_next_to_it(self):
        b = secrets_store.get_backend()
        self.assertEqual(b.backend_name, "file")
        self.assertEqual(b.path, self.secrets)

    def test_choice(self):
        with mock.patch.dict(os.environ, {"PM_SECRETS": "keychain"}):
            self.assertEqual(secrets_store.get_backend().backend_name,
                             "keychain")
        with mock.patch.dict(os.environ, {"PM_SECRETS": "bogus"}):
            with self.assertRaises(ValueError):
                secrets_store.get_backend()
        default = secrets_store._default_db()
        with mock.patch.object(sys, "platform", "linux"):
            self.assertEqual(secrets_store.get_backend(default).backend_name,
                             "file")
        with mock.patch.object(sys, "platform", "darwin"), \
                mock.patch.object(secrets_store.os, "access",
                                  return_value=True):
            # Only constructed here, never called.
            self.assertEqual(secrets_store.get_backend(default).backend_name,
                             "keychain")
        with mock.patch.dict(os.environ, {"PM_SECRETS": "file"}):
            self.assertEqual(secrets_store.get_backend(default).backend_name,
                             "file")

    def test_set_get_delete_and_modes(self):
        d = os.path.join(self.tmp, "new", "dir")
        b = secrets_store.FileBackend(os.path.join(d, "secrets.json"))
        self.assertIsNone(b.get_key("gpt"))
        self.assertFalse(b.delete_key("gpt"))
        b.set_key("gpt", "  %s\n" % PLANTED)
        b.set_key("other", "sk-other-0000000000")
        self.assertKey(b.get_key("gpt"))
        self.assertTrue(b.has_key("other"))
        self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(b.path).st_mode), 0o600)
        self.assertEqual(sorted(f for f in os.listdir(d)
                                if f.endswith(".tmp")), [])
        self.assertTrue(b.delete_key("gpt"))
        self.assertIsNone(b.get_key("gpt"))
        self.assertTrue(b.has_key("other"))
        self.assertNotIn(PLANTED, repr(b))

    def test_loose_mode_warns_and_next_write_fixes(self):
        b = secrets_store.FileBackend(self.secrets)
        b.set_key("gpt", PLANTED)
        os.chmod(self.secrets, 0o644)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertKey(b.get_key("gpt"))
        self.assertIn("0644", err.getvalue())
        self.assertNotIn(PLANTED, err.getvalue())
        b.set_key("x", "sk-xxxxxxxxxxxxxxxx")
        self.assertEqual(stat.S_IMODE(os.stat(self.secrets).st_mode), 0o600)

    def test_symlink_and_corrupt_file_refused_without_contents(self):
        target = os.path.join(self.tmp, "elsewhere.json")
        with open(target, "w") as f:
            f.write('{"keys": {"gpt": "%s"}}' % PLANTED)
        os.symlink(target, self.secrets)
        b = secrets_store.FileBackend(self.secrets)
        with self.assertRaises(secrets_store.SecretError) as cm:
            b.get_key("gpt")
        self.assertIn("symlink", str(cm.exception))
        os.unlink(self.secrets)
        with open(self.secrets, "w") as f:
            f.write('{"keys": {"gpt": "%s"' % PLANTED)
        os.chmod(self.secrets, 0o600)
        with self.assertRaises(secrets_store.SecretError) as cm:
            b.get_key("gpt")
        self.assertNotIn(PLANTED, str(cm.exception))

    def test_check_key(self):
        for bad in ("", "   ", "has space inside", "a\nb", "é" * 20,
                    "x" * 5000, None, 3):
            with self.assertRaises(ValueError) as cm:
                secrets_store.check_key(bad)
            if isinstance(bad, str) and len(bad) > 3:
                self.assertNotIn(bad.strip(), str(cm.exception))
        self.assertEqual(secrets_store.key_hint(PLANTED), "DKEY")
        self.assertEqual(secrets_store.key_hint("short-key"), "")

    def test_redact(self):
        r = secrets_store.redact
        self.assertEqual(r("x %s y" % PLANTED, PLANTED), "x [redacted] y")
        self.assertEqual(r("key sk-PLANTED-zq7X...", PLANTED),
                         "key [redacted]...")
        self.assertEqual(r("nothing here", PLANTED), "nothing here")


class TestKeychainBackend(TempDBCase):
    """Against a fake ``security``: what a real call would see."""

    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.tmp, "security")
        with open(self.fake, "w") as f:
            f.write(FAKE_SECURITY % {"python": sys.executable})
        os.chmod(self.fake, 0o700)
        self.state = os.path.join(self.tmp, "kc.json")
        self.log = os.path.join(self.tmp, "kc.log")
        env = mock.patch.dict(os.environ, {"FAKE_SECURITY_STATE": self.state,
                                           "FAKE_SECURITY_LOG": self.log})
        env.start()
        self.addCleanup(env.stop)
        self.kc = secrets_store.KeychainBackend(security=self.fake)

    def test_round_trip_key_never_in_argv(self):
        tricky = PLANTED + '"\\$`\'x'
        self.assertFalse(self.kc.has_key("gpt"))
        self.assertIsNone(self.kc.get_key("gpt"))
        self.kc.set_key("gpt", tricky)
        self.kc.set_key("gpt", PLANTED)  # -U replaces
        self.assertTrue(self.kc.has_key("gpt"))
        self.assertKey(self.kc.get_key("gpt"))
        with open(self.state) as f:
            self.assertKey(json.load(f).get("claude-pm/gpt"))
        self.kc.set_key("odd", tricky)
        self.assertKey(self.kc.get_key("odd"), tricky)
        self.assertTrue(self.kc.delete_key("gpt"))
        self.assertFalse(self.kc.delete_key("gpt"))
        with open(self.log) as f:
            argvs = [json.loads(line)["argv"] for line in f]
        self.assertIn(["-i"], argvs)
        for argv in argvs:
            self.assertNotIn(PLANTED[:12], " ".join(argv), safe(argv))
        find = [a for a in argvs if a and a[0] == "find-generic-password"]
        self.assertIn(["find-generic-password", "-a", "gpt", "-s",
                       "claude-pm", "-w"], find)

    def test_failed_add_is_an_error_without_the_key(self):
        broken = os.path.join(self.tmp, "broken")
        with open(broken, "w") as f:
            f.write("#!/bin/sh\necho 'add-generic-password: returned 1' "
                    ">&2\nexit 0\n")
        os.chmod(broken, 0o700)
        kc = secrets_store.KeychainBackend(security=broken)
        with self.assertRaises(secrets_store.SecretError) as cm:
            kc.set_key("gpt", PLANTED)
        self.assertNotIn(PLANTED, str(cm.exception))
        missing = secrets_store.KeychainBackend(
            security=os.path.join(self.tmp, "nope"))
        with self.assertRaises(secrets_store.SecretError):
            missing.get_key("gpt")

    def test_registry_with_keychain_backend(self):
        models.add_model(self.conn, "gpt", "openai", "gpt-test")
        with mock.patch.object(secrets_store, "SECURITY", self.fake), \
                mock.patch.dict(os.environ, {"PM_SECRETS": "keychain"}):
            m = model_registry.set_key(self.conn, "gpt", PLANTED)
            self.assertEqual((m["backend"], m["has_key"], m["key_hint"]),
                             ("keychain", True, "DKEY"))
            self.assertKey(model_registry.resolve_key(self.conn, "gpt"))
            model_registry.remove(self.conn, "gpt")
        with open(self.state) as f:
            self.assertEqual(json.load(f), {})
        self.assertFalse(os.path.exists(self.secrets))


# ---------------------------------------------------------------- registry

class TestRegistry(TempDBCase):
    def test_presets_and_validation(self):
        m = model_registry.add(self.conn, "gpt", preset="openai",
                               model_id="gpt-5")
        self.assertEqual((m["provider"], m["base_url"], m["api_key_env"]),
                         ("openai", "https://api.openai.com/v1",
                          "OPENAI_API_KEY"))
        m = model_registry.add(self.conn, "llama", preset="ollama",
                               model_id="llama3",
                               base_url="http://127.0.0.1:11434/v1")
        self.assertEqual((m["provider"], m["base_url"]),
                         ("openai-compatible", "http://127.0.0.1:11434/v1"))
        m = model_registry.add(self.conn, "lms", preset="lmstudio",
                               model_id="qwen")
        self.assertEqual(m["base_url"], "http://localhost:1234/v1")
        bad = [dict(provider="openai"),  # no model id
               dict(model_id="x"),  # no provider
               dict(provider="openai", model_id="x", base_url="ftp://h/"),
               dict(provider="openai", model_id="x",
                    base_url="https://u:p@h/v1"),
               dict(provider="openai", model_id="x",
                    options={"api_key": "x"}),
               dict(provider="openai", model_id="x", preset="nope")]
        for kw in bad:
            with self.assertRaises(ValueError, msg=kw):
                model_registry.add(self.conn, "z", **kw)

    def test_worker_model_must_be_enabled_and_registered(self):
        db.upsert_project(self.conn, "p")
        self.assertEqual(db.get_project(self.conn, "p")["worker_model"],
                         "opus")
        with self.assertRaises(ValueError) as cm:
            db.upsert_project(self.conn, "p", worker_model="gpt")
        self.assertIn("enabled models: haiku, opus, sonnet",
                      str(cm.exception))
        model_registry.add(self.conn, "gpt", provider="openai",
                           model_id="gpt-5", enabled=False)
        with self.assertRaises(ValueError) as cm:
            db.upsert_project(self.conn, "p", worker_model="gpt")
        self.assertIn("disabled", str(cm.exception))
        model_registry.set_enabled(self.conn, "gpt", True)
        db.upsert_project(self.conn, "p", worker_model="gpt")
        with self.assertRaises(ValueError):
            squads.add_squad(self.conn, "p", "api", worker_model="nope")
        squads.add_squad(self.conn, "p", "api", worker_model="gpt")
        with self.assertRaises(ValueError):
            squads.update_squad(self.conn, "p", "api", worker_model="nope")
        squads.update_squad(self.conn, "p", "api", worker_model="haiku")
        for f in (lambda: model_registry.set_enabled(self.conn, "gpt", False),
                  lambda: model_registry.remove(self.conn, "gpt")):
            with self.assertRaises(ValueError) as cm:
                f()
            self.assertIn("project p", str(cm.exception))

    def test_remove_deletes_key_and_resolve_prefers_env(self):
        model_registry.add(self.conn, "gpt", provider="openai",
                           model_id="gpt-5", api_key_env="PM_TEST_KEY")
        self.assertIsNone(model_registry.resolve_key(self.conn, "gpt"))
        model_registry.set_key(self.conn, "gpt", PLANTED)
        self.assertKey(model_registry.resolve_key(self.conn, "gpt"))
        with mock.patch.dict(os.environ, {"PM_TEST_KEY": "sk-from-env-1"}):
            self.assertKey(model_registry.resolve_key(self.conn, "gpt"),
                           "sk-from-env-1")
        with mock.patch.dict(os.environ, {"PM_TEST_KEY": ""}):
            self.assertKey(model_registry.resolve_key(self.conn, "gpt"))
        out = model_registry.remove(self.conn, "gpt")
        self.assertTrue(out["key_deleted"])
        self.assertIsNone(secrets_store.get_backend().get_key("gpt"))
        with self.assertRaises(KeyError):
            model_registry.resolve_key(self.conn, "gpt")


class TestProviderCalls(TempDBCase):
    def add(self, base, provider="openai", model_id="gpt-test", **kw):
        return model_registry.add(self.conn, "m", provider=provider,
                                  model_id=model_id, base_url=base, **kw)

    def test_ok_with_bearer_and_model_listed(self):
        s = self.stub(ids=("gpt-test", "other"))
        self.add(s.base)
        model_registry.set_key(self.conn, "m", PLANTED)
        r = model_registry.test_model(self.conn, "m")
        self.assertTrue(r["ok"], safe(r))
        self.assertEqual((r["status"], r["model_listed"], r["key_source"]),
                         (200, True, "stored"))
        self.assertEqual(s.requests[0]["path"], "/v1/models")
        self.assertKey(s.requests[0]["headers"]["Authorization"],
                       "Bearer " + PLANTED)
        self.assertNotIn(PLANTED, json.dumps(r))

    def test_model_not_listed_and_local_needs_no_key(self):
        s = self.stub(ids=("llama3",))
        self.add(s.base, provider="openai-compatible")
        r = model_registry.test_model(self.conn, "m")
        self.assertEqual((r["ok"], r["model_listed"], r["key_source"]),
                         (True, False, None))
        self.assertNotIn("Authorization", s.requests[0]["headers"])

    def test_anthropic_headers(self):
        s = self.stub(ids=("claude-x",))
        self.add(s.base, provider="anthropic", model_id="claude-x",
                 runner="http")
        model_registry.set_key(self.conn, "m", PLANTED)
        r = model_registry.test_model(self.conn, "m")
        self.assertTrue(r["model_listed"], safe(r))
        h = {k.lower(): v for k, v in s.requests[0]["headers"].items()}
        self.assertKey(h["x-api-key"])
        self.assertEqual(h["anthropic-version"], "2023-06-01")
        self.assertNotIn("authorization", h)

    def test_401_echo_is_redacted(self):
        for mode in ("401", "401raw"):
            s = self.stub(mode)
            models.delete_model(self.conn, "m") if models.get_model(
                self.conn, "m") else None
            self.add(s.base)
            model_registry.set_key(self.conn, "m", PLANTED)
            r = model_registry.test_model(self.conn, "m")
            self.assertEqual((r["ok"], r["status"]), (False, 401))
            self.assertNotIn(PLANTED[3:15], json.dumps(r), safe(r))
            if mode == "401":
                self.assertIn("Incorrect API key", r["error"])

    def test_timeout_redirect_refused_and_errors(self):
        s = self.stub("slow")
        self.add(s.base)
        r = model_registry.test_model(self.conn, "m", timeout=0.3)
        self.assertFalse(r["ok"])
        self.assertIn("timed out", r["error"])
        s2 = self.stub("redirect")
        models.update_model(self.conn, "m", base_url=s2.base)
        r = model_registry.test_model(self.conn, "m", timeout=10)
        self.assertEqual((r["ok"], r["status"]), (False, 302), r)
        self.assertEqual(len(s2.requests), 1)
        s3 = self.stub("notjson")
        models.update_model(self.conn, "m", base_url=s3.base)
        r = model_registry.test_model(self.conn, "m", timeout=10)
        self.assertIn("not JSON", r["error"])
        # Nothing listening.
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        models.update_model(self.conn, "m",
                            base_url="http://127.0.0.1:%d/v1" % port)
        r = model_registry.test_model(self.conn, "m", timeout=10)
        self.assertIn("can't connect", r["error"])

    def test_remote_without_key_and_command_and_agent(self):
        self.add("https://api.example.invalid/v1")
        r = model_registry.test_model(self.conn, "m")
        self.assertFalse(r["ok"])
        self.assertIn("no API key", r["error"])
        model_registry.add(self.conn, "cmd", provider="command",
                           model_id="x", runner="command",
                           options={"command": ["sh", "-c", "true"]})
        self.assertTrue(model_registry.test_model(self.conn, "cmd")["ok"])
        model_registry.add(self.conn, "cmd1", provider="command",
                           model_id="x", options={"command": "sh -c true"})
        self.assertTrue(model_registry.test_model(self.conn, "cmd1")["ok"])
        model_registry.add(self.conn, "cmd2", provider="command",
                           model_id="x",
                           options={"command": ["no-such-runner-xyz"]})
        r = model_registry.test_model(self.conn, "cmd2")
        self.assertIn("not found", r["error"])
        model_registry.add(self.conn, "cmd3", provider="command",
                           model_id="x", runner="command")
        r = model_registry.test_model(self.conn, "cmd3")
        self.assertIn("no runner command", r["error"])
        self.assertTrue(model_registry.test_model(self.conn, "opus")["ok"])


# ---------------------------------------------------------------- CLI

class CLIMixin:
    def run_pm(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            rc = cli.main(list(argv))
        self.outputs.append(out.getvalue() + err.getvalue())
        return rc, out.getvalue(), err.getvalue()

    def ok(self, *argv, **kw):
        rc, out, err = self.run_pm(*argv, **kw)
        self.assertEqual(rc, 0, safe("pm %s: %s" % (argv, err)))
        return out


class TestModelCLI(CLIMixin, TempDBCase):
    def setUp(self):
        super().setUp()
        self.outputs = []

    def test_commands(self):
        self.ok("model", "add", "gpt", "--preset", "openai", "--model-id",
                "gpt-5", "--option", "temperature=0.2", "--option",
                "style=terse")
        d = json.loads(self.ok("--json", "model", "show", "gpt"))
        self.assertEqual(d["options"], {"temperature": 0.2,
                                        "style": "terse"})
        self.ok("model", "update", "gpt", "--unset-option", "style",
                "--model-id", "gpt-5.1")
        d = json.loads(self.ok("--json", "model", "show", "gpt"))
        self.assertEqual((d["options"], d["model_id"]),
                         ({"temperature": 0.2}, "gpt-5.1"))
        out = self.ok("model", "set-key", "gpt", stdin=PLANTED + "\n")
        self.assertIn("...DKEY", out)
        self.assertIn("file store", out)
        listing = json.loads(self.ok("--json", "model", "list"))
        self.assertEqual(listing["key_backend"], "file")
        row = [m for m in listing["models"] if m["name"] == "gpt"][0]
        self.assertEqual((row["has_key"], row["key_hint"]), (True, "DKEY"))
        self.ok("model", "disable", "gpt")
        self.assertEqual([m["name"] for m in json.loads(self.ok(
            "--json", "model", "list", "--disabled"))["models"]], ["gpt"])
        rc, _, err = self.run_pm("-p", "x", "project", "set",
                                 "--worker-model", "gpt")
        self.assertEqual(rc, 2)
        self.assertIn("disabled", err)
        self.ok("model", "enable", "gpt")
        self.ok("-p", "x", "project", "set", "--worker-model", "gpt")
        rc, _, err = self.run_pm("model", "remove", "gpt")
        self.assertEqual(rc, 2)
        self.assertIn("in use", err)
        self.ok("-p", "x", "squad", "add", "api", "--worker-model", "haiku")
        rc, _, err = self.run_pm("-p", "x", "squad", "update", "api",
                                 "--worker-model", "nope")
        self.assertIn("enabled models:", err)
        self.ok("-p", "x", "project", "set", "--worker-model", "opus")
        out = self.ok("model", "clear-key", "gpt")
        self.assertIn("deleted the stored key", out)
        self.ok("model", "remove", "gpt")
        rc, _, err = self.run_pm("model", "show", "gpt")
        self.assertEqual(rc, 2)

    def test_set_key_rejects_empty_and_has_no_flag(self):
        self.ok("model", "add", "gpt", "--provider", "openai",
                "--model-id", "g")
        rc, _, err = self.run_pm("model", "set-key", "gpt", stdin="\n")
        self.assertEqual(rc, 2)
        self.assertIn("empty", err)
        rc, _, err = self.run_pm("model", "set-key", "gpt", "--key", "x")
        self.assertEqual(rc, 2)
        # A terminal: a hidden getpass prompt.
        from pmtool import model_cli
        with mock.patch("pmtool.model_cli.getpass.getpass",
                        return_value=PLANTED) as gp, \
                mock.patch("pmtool.model_cli.sys") as fake_sys:
            fake_sys.stdin.isatty.return_value = True
            self.assertKey(model_cli._read_key("gpt"))
            gp.assert_called_once()

    def test_test_command_exit_codes(self):
        s = self.stub(ids=("llama3",))
        self.ok("model", "add", "local", "--provider", "openai-compatible",
                "--model-id", "llama3", "--base-url", s.base)
        out = self.ok("model", "test", "local")
        self.assertIn("is in the provider's list", out)
        self.ok("model", "add", "far", "--provider", "openai",
                "--model-id", "x", "--base-url",
                "https://api.example.invalid/v1")
        rc, out, _ = self.run_pm("model", "test", "far")
        self.assertEqual(rc, 1)
        self.assertIn("no API key", out)


# ---------------------------------------------------------------- API

class APIMixin:
    def start_server(self):
        self.srv = server.BoardServer("127.0.0.1", 0)
        self.srv.quiet = True
        self.host = "127.0.0.1:%d" % self.srv.port
        t = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            t.join(5)
        self.addCleanup(stop)

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        self.addCleanup(c.close)
        hdrs = {"Host": self.host}
        if method != "GET":
            hdrs["X-PM-Token"] = self.srv.write_token
        if body is not None:
            body = body if isinstance(body, bytes) else \
                json.dumps(body).encode()
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        c.request(method, path, body=body, headers=hdrs)
        r = c.getresponse()
        data = r.read().decode()
        self.outputs.append(data + json.dumps(dict(r.getheaders())))
        return r.status, (json.loads(data) if data else None)


class TestModelAPI(APIMixin, TempDBCase):
    def setUp(self):
        super().setUp()
        self.outputs = []
        self.start_server()

    def test_crud_and_key_routes(self):
        st, d = self.request("GET", "/api/models")
        self.assertEqual(st, 200)
        self.assertEqual([m["name"] for m in d["models"]],
                         ["haiku", "opus", "sonnet"])
        self.assertEqual(d["key_backend"], "file")
        st, d = self.request("POST", "/api/models", {
            "name": "gpt", "preset": "openai", "model_id": "gpt-5"})
        self.assertEqual(st, 201, d)
        st, d = self.request("POST", "/api/models", {
            "name": "gpt", "provider": "openai", "model_id": "gpt-5"})
        self.assertEqual(st, 409)
        st, d = self.request("POST", "/api/models", {
            "name": "x", "provider": "openai", "model_id": "m",
            "api_key": PLANTED})
        self.assertEqual(st, 400)
        st, d = self.request("POST", "/api/models/gpt", {"enabled": False})
        self.assertEqual((st, d["enabled"]), (200, False))
        st, d = self.request("POST", "/api/models/gpt",
                             {"base_url": "javascript:alert(1)"})
        self.assertEqual(st, 400)
        st, d = self.request("PUT", "/api/models/gpt/key", {"key": PLANTED})
        self.assertEqual((st, d["has_key"], d["key_hint"]),
                         (200, True, "DKEY"))
        st, d = self.request("GET", "/api/models/gpt")
        self.assertEqual((st, d["has_key"]), (200, True))
        st, d = self.request("PUT", "/api/models/gpt/key", {"key": ""})
        self.assertEqual(st, 400)
        st, d = self.request("PUT", "/api/models/nope/key", {"key": PLANTED})
        self.assertEqual(st, 404)
        st, d = self.request("DELETE", "/api/models/gpt/key")
        self.assertEqual((st, d["has_key"], d["key_deleted"]),
                         (200, False, True))
        st, d = self.request("PUT", "/api/models/gpt/key", {"key": PLANTED})
        db.upsert_project(self.conn, "alpha")  # worker_model opus
        st, d = self.request("DELETE", "/api/models/opus")
        self.assertEqual(st, 409)
        st, d = self.request("DELETE", "/api/models/gpt")
        self.assertEqual((st, d["key_deleted"]), (200, True))
        self.assertIsNone(secrets_store.get_backend().get_key("gpt"))
        st, d = self.request("GET", "/api/models/gpt")
        self.assertEqual(st, 404)

    def test_guards(self):
        st, d = self.request("PUT", "/api/models/opus/key", {"key": PLANTED},
                             headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403)
        st, d = self.request("PUT", "/api/models/opus/key",
                             json.dumps({"key": PLANTED}).encode(),
                             headers={"Content-Type": "text/plain"})
        self.assertEqual(st, 415)
        st, d = self.request("PUT", "/api/models", {"key": PLANTED})
        self.assertEqual(st, 405)
        st, d = self.request("GET", "/api/models/opus/key")
        self.assertEqual(st, 405)
        st, d = self.request("GET", "/api/models/a/b/c")
        self.assertEqual(st, 404)
        st, d = self.request("POST", "/api/models", b"x" * (70 * 1024))
        self.assertEqual(st, 413)
        with mock.patch("pmtool.model_api._loopback_client",
                        return_value=False):
            st, d = self.request("PUT", "/api/models/opus/key",
                                 {"key": PLANTED})
            self.assertEqual(st, 403)
            st, d = self.request("DELETE", "/api/models/opus/key")
            self.assertEqual(st, 403)
        self.assertFalse(models.get_model(self.conn, "opus")["has_key"])

    def test_oversize_body_gets_its_413_not_a_reset(self):
        # test_guards' 70 KB POST was flaky once: the server answered 413
        # and closed without reading the body, so a client still sending it
        # got a reset (BrokenPipeError / ConnectionResetError). With 1 MB
        # that was most attempts (135 of 2000 got the 413); the server now
        # half-closes and discards the rest (BoardHandler._linger).
        for _ in range(20):
            st, d = self.request("POST", "/api/models", b"x" * (1 << 20))
            self.assertEqual(st, 413)
            self.assertIn("too large", d["error"])

    def test_loopback_client_check(self):
        from pmtool import model_api
        h = mock.Mock()
        for addr, ok in (("127.0.0.1", True), ("::1", True),
                         ("::ffff:127.0.0.1", True), ("10.0.0.2", False),
                         ("192.168.1.5", False), ("", False)):
            h.client_address = (addr, 1)
            self.assertEqual(model_api._loopback_client(h), ok, addr)

    def test_test_route(self):
        s = self.stub(ids=("gpt-test",))
        self.request("POST", "/api/models", {
            "name": "gpt", "provider": "openai", "model_id": "gpt-test",
            "base_url": s.base})
        st, d = self.request("POST", "/api/models/gpt/test", {})
        self.assertEqual((st, d["ok"], d["model_listed"]), (200, True, True))


# ---------------------------------------------------------------- planted

class TestPlantedKeyNeverLeaks(CLIMixin, APIMixin, TempDBCase):
    """Plant a key, drive every command and endpoint (including error
    paths), then grep every output, the events, the DB and the logs."""

    def setUp(self):
        super().setUp()
        self.outputs = []
        os.environ["PM_TEST_KEY"] = PLANTED

    def tearDown(self):
        os.environ.pop("PM_TEST_KEY", None)

    def test_planted_key(self):
        ok401 = self.stub("401")
        ok401raw = self.stub("401raw")
        good = self.stub(ids=("gpt-test",))
        slow = self.stub("slow")
        redirect = self.stub("redirect")
        notjson = self.stub("notjson")
        p = self.ok
        p("model", "add", "gpt", "--provider", "openai", "--model-id",
          "gpt-test", "--base-url", good.base)
        p("model", "set-key", "gpt", stdin=PLANTED)
        p("model", "set-key", "gpt", stdin="  %s  \n" % PLANTED)
        for argv in (("model", "list"), ("model", "show", "gpt"),
                     ("model", "test", "gpt"), ("--json", "model", "list"),
                     ("--json", "model", "show", "gpt"),
                     ("--json", "model", "test", "gpt"),
                     ("-p", "proj", "project", "set", "--worker-model",
                      "gpt"),
                     ("-p", "proj", "project", "show"),
                     ("-p", "proj", "status"), ("-p", "proj", "log"),
                     ("--json", "-p", "proj", "log")):
            p(*argv)
        # Error paths.
        for argv, stdin in (
                (("model", "set-key", "gpt"), PLANTED + " trailing"),
                (("model", "set-key", "gpt"), PLANTED + "\n" + PLANTED),
                (("model", "set-key", "nope"), PLANTED),
                (("model", "set-key", "gpt", PLANTED), ""),
                (("model", "set-key", "gpt", "--key", PLANTED), ""),
                (("model", "set-key", "gpt", "--json", "--key=" + PLANTED),
                 ""),
                (("--json", "model", "set-key", "gpt"), "é" + PLANTED),
                (("model", "add", "bad", "--provider", "openai",
                  "--model-id", "x", "--base-url", "ftp://nope"), ""),
                (("model", "add", "bad2", "--provider", "openai",
                  "--model-id", "x", "--option", "token=" + PLANTED), ""),
                (("model", "disable", "gpt"), ""),
                (("model", "remove", "gpt"), "")):
            rc, _, _ = self.run_pm(*argv, stdin=stdin)
            self.assertNotEqual(rc, 0, argv[:3])
        # Env var wins, and 401s that echo the key (JSON and raw text).
        p("model", "add", "envm", "--provider", "openai", "--model-id",
          "gpt-test", "--base-url", ok401.base, "--api-key-env",
          "PM_TEST_KEY")
        for base in (ok401.base, ok401raw.base, slow.base, redirect.base,
                     notjson.base):
            p("model", "update", "envm", "--base-url", base)
            with mock.patch.object(model_registry, "TEST_TIMEOUT", 0.3):
                self.run_pm("model", "test", "envm")
                self.run_pm("--json", "model", "test", "envm")
        self.assertTrue(any("Incorrect API key" in o for o in self.outputs))
        # The board API.
        self.start_server()
        req = self.request
        req("GET", "/api/models")
        req("GET", "/api/models/gpt")
        req("PUT", "/api/models/gpt/key", {"key": PLANTED})
        req("PUT", "/api/models/gpt/key", {"key": PLANTED + " x"})
        req("PUT", "/api/models/gpt/key", {"key": [PLANTED]})
        req("PUT", "/api/models/gpt/key", {"key": PLANTED, "extra": PLANTED})
        req("PUT", "/api/models/gpt/key", {"secret": PLANTED})
        req("PUT", "/api/models/gpt/key", {PLANTED: 1})
        req("POST", "/api/models/gpt/test", None)
        req("PUT", "/api/models/nope/key", {"key": PLANTED})
        req("PUT", "/api/models/gpt/key", b'{"key": "' +
            PLANTED.encode() + b'"')  # invalid JSON
        req("PUT", "/api/models/gpt/key", {"key": PLANTED},
            headers={"Origin": "http://evil.example"})
        req("POST", "/api/models", {"name": "k", "provider": "openai",
                                    "model_id": "x", "key": PLANTED})
        req("POST", "/api/models", {"name": "k", "provider": "openai",
                                    "model_id": "x", "options": {
                                        "api_key": PLANTED}})
        req("POST", "/api/models/gpt", {"api_key": PLANTED})
        for base in (good.base, ok401.base, ok401raw.base, notjson.base):
            req("POST", "/api/models/gpt", {"base_url": base})
            req("POST", "/api/models/gpt/test", {})
        req("POST", "/api/models/envm/test", {})
        req("DELETE", "/api/models/gpt/key")
        req("PUT", "/api/models/gpt/key", {"key": PLANTED})
        req("GET", "/api/events?limit=500")
        req("GET", "/api/projects/proj")
        req("DELETE", "/api/models/gpt")  # in use: refused
        self.ok("-p", "proj", "project", "set", "--worker-model", "opus")
        req("DELETE", "/api/models/gpt")
        p("model", "remove", "envm")
        # The key was used: the 401 stub saw it.
        seen = json.dumps(ok401.requests)
        self.assertTrue(PLANTED in seen, "the stub never got the key")
        # ... but appears in no output, event, or DB row.
        self.assertGreater(len(self.outputs), 40)
        leaks = [i for i, o in enumerate(self.outputs)
                 if PLANTED in o or PLANTED[3:20] in o]
        self.assertEqual(leaks, [], "outputs %s contain the key: %s" % (
            leaks, safe([self.outputs[i] for i in leaks])))
        self.conn.close()
        self.conn = db.connect()
        dump = "\n".join(self.conn.iterdump())
        self.assertNotIn(PLANTED, dump, "the DB contains the key")
        self.assertNotIn(PLANTED[3:20], dump)
        events = json.dumps([dict(r) for r in self.conn.execute(
            "SELECT * FROM events").fetchall()])
        self.assertNotIn(PLANTED[3:20], events)
        for name in os.listdir(self.tmp):
            path = os.path.join(self.tmp, name)
            if name.startswith("pm.db") and os.path.isfile(path):
                with open(path, "rb") as f:
                    self.assertNotIn(PLANTED.encode(), f.read(), name)
        # Removing the models removed their keys.
        with open(self.secrets) as f:
            self.assertEqual(json.load(f)["keys"], {})


if __name__ == "__main__":
    unittest.main()
