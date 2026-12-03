"""Settings > Models offers the Codex preset (task model-form-codex-preset):
``POST /api/model-discover/codex`` and ``.../register`` (pm model discover
codex [--register] from the board, pmtool/routes/model_discover.py), the
codex branch of ``POST /api/models/<name>/test``, the form's words, and in
headless Chrome (PM_BROWSER_TESTS=1), keyboard only: adding a Codex model,
finding and registering Codex's models, and the Test result.

Every ``codex`` here is a fake (``PM_CODEX_BIN``, or a stub first on PATH
for the guard's refusal): no real codex, claude or provider, no network,
and never ``codex exec``. Each process the fake starts is checked gone.
"""

import http.client
import json
import os
import re
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import codex_models, codex_preflight, codex_sandbox, db
from tests import board_files
from tests.test_codex_preflight import gone
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG = os.path.join(ROOT, "tests", "fixtures", "codex-debug-models.json")

FAKE = r'''#!%(python)s
"""Fake codex: --version, login status ($FAKE_LOGIN_RC), debug models
[--bundled] ($FAKE_DEBUG: ok, none, fail-refresh, sleep). Records each
call; refuses exec. Never outlives its deadline."""
import json, os, sys, time

with open(os.environ["FAKE_CALLS"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
args = sys.argv[1:]
if args == ["--version"]:
    print("codex-cli 0.172.0")
    sys.exit(0)
if args[:2] == ["login", "status"]:
    sys.exit(int(os.environ.get("FAKE_LOGIN_RC", "0")))
if args[:2] == ["debug", "models"]:
    mode = os.environ.get("FAKE_DEBUG", "ok")
    if mode == "none":
        sys.exit(2)
    if mode == "fail-refresh" and args[2:] != ["--bundled"]:
        sys.exit(1)
    if mode == "sleep":
        with open(os.environ["FAKE_PIDS"], "a") as f:
            f.write("%%d\n" %% os.getpid())
        end = time.monotonic() + 20
        while time.monotonic() < end and os.getppid() != 1:
            time.sleep(0.05)
        sys.exit(0)
    with open(os.environ["FAKE_CATALOG"]) as f:
        sys.stdout.write(f.read())
    sys.exit(0)
sys.exit(97)
'''


class FakeCodex:
    """A fake codex in ``tmp`` named by PM_CODEX_BIN for the test."""

    def __init__(self, case, tmp, **env):
        bindir = os.path.join(tmp, "codex-bin")
        os.makedirs(bindir, exist_ok=True)
        self.path = os.path.join(bindir, "codex")
        with open(self.path, "w") as f:
            f.write(FAKE % {"python": sys.executable})
        os.chmod(self.path, 0o755)
        self.calls_file = os.path.join(tmp, "codex-calls.jsonl")
        self.pids = os.path.join(tmp, "codex-pids.txt")
        values = {"PM_CODEX_BIN": self.path, "FAKE_CALLS": self.calls_file,
                  "FAKE_PIDS": self.pids, "FAKE_CATALOG": CATALOG,
                  "FAKE_DEBUG": "ok", "FAKE_LOGIN_RC": "0"}
        values.update(env)
        patch = mock.patch.dict(os.environ, values)
        patch.start()
        case.addCleanup(patch.stop)
        case.addCleanup(self.nothing_left, case)

    def calls(self):
        try:
            with open(self.calls_file) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def nothing_left(self, case):
        try:
            with open(self.pids) as f:
                pids = [int(x) for x in f.read().split()]
        except OSError:
            pids = []
        left = []
        for pid in pids:
            end = time.monotonic() + 3
            while not gone(pid) and time.monotonic() < end:
                time.sleep(0.05)
            if not gone(pid):
                left.append(pid)
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        case.assertEqual(left, [], "fake codex processes outlived the test")
        case.assertNotIn("exec", [c[0] for c in self.calls() if c])


def raw_rows(dbfile):
    conn = sqlite3.connect(dbfile)
    try:
        return conn.execute("SELECT * FROM models ORDER BY name").fetchall()
    finally:
        conn.close()


class CodexRouteCase(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeCodex(self, self._tmp.name)

    def add(self, *argv):
        rc, out, err = self.pm("model", "add", *argv)
        self.assertEqual(rc, 0, out + err)

    def discover(self, body=None, status=200, register=False):
        path = "/api/model-discover/codex" + ("/register" if register
                                              else "")
        return self.post(path, {} if body is None else body, status)


class TestCodexDiscoverRoute(CodexRouteCase):
    def test_lists_the_clis_shape(self):
        self.add("trial-cli", "--provider", "openai", "--model-id",
                 "gpt-5-codex", "--runner", "codex")
        self.add("astra-by-hand", "--preset", "codex", "--model-id",
                 "gpt-6.2-astra")
        self.add("gpt-6.1-terra", "--provider", "anthropic", "--model-id",
                 "x")
        before = raw_rows(self.dbfile)
        data = self.discover()
        rc, out, err = self.pm("-p", "alpha", "--json", "model", "discover",
                               "codex")
        self.assertEqual(rc, 0, out + err)
        cli = json.loads(out)
        summary = data.pop("summary")
        texts = [m.pop("text") for m in data["models"]]
        self.assertEqual(data, cli)
        self.assertEqual(summary, "Codex 0.172.0 (%s), catalog refreshed "
                         "for your login: 4 models" % self.fake.path)
        self.assertEqual([(m["slug"], m["state"]) for m in data["models"]], [
            ("gpt-6.2-sol", "new"), ("gpt-6.2-astra", "registered"),
            ("gpt-6.1-terra", "taken"), ("fixture bad slug!", "invalid")])
        self.assertEqual(texts[:3], [
            "new", "registered as astra-by-hand",
            "exists, not changed: the name gpt-6.1-terra is another "
            "model's"])
        self.assertEqual(data["missing"], [{"name": "trial-cli",
                                            "model_id": "gpt-5-codex"}])
        self.assertEqual(raw_rows(self.dbfile), before)  # a read
        self.assertEqual(self.fake.calls()[:2],
                         [["--version"], ["debug", "models"]])
        # --all adds the hidden ones.
        slugs = [m["slug"] for m in self.discover({"all": True})["models"]]
        self.assertIn("codex-auto-review", slugs)

    def test_registers_only_the_confirmed_new_ones(self):
        self.add("gpt-6.1-terra", "--provider", "anthropic", "--model-id",
                 "x")
        mine = raw_rows(self.dbfile)
        data = self.discover({"names": ["gpt-6.2-sol", "gpt-6.1-terra",
                                        "not-in-catalog"]}, register=True)
        self.assertEqual(data["registered"], ["gpt-6.2-sol"])
        states = {m["slug"]: (m["state"], m["text"]) for m in data["models"]}
        self.assertEqual(states["gpt-6.2-sol"][0], "registered")
        self.assertEqual(states["gpt-6.2-sol"][1], "registered as "
                         "gpt-6.2-sol (%s)" % codex_models.UNVERIFIED)
        self.assertEqual(states["gpt-6.2-astra"][0], "new")  # not chosen
        self.assertEqual(states["gpt-6.1-terra"][0], "taken")
        m = self.get("/api/models/gpt-6.2-sol")
        self.assertEqual((m["provider"], m["runner"], m["model_id"]),
                         ("openai", "codex", "gpt-6.2-sol"))
        self.assertEqual(m["options"]["sandbox"], "none")
        self.assertEqual(m["options"]["host_alias"], {"codex": "gpt-6.2-sol"})
        d = m["options"]["discovered"]
        self.assertEqual((d["from"], d["codex"], d["verified"]),
                         ("codex debug models", "0.172.0", False))
        # The model that was there is untouched, and asking again adds
        # nothing that exists.
        rows = {r[0]: r for r in raw_rows(self.dbfile)}
        self.assertEqual(rows["gpt-6.1-terra"],
                         {r[0]: r for r in mine}["gpt-6.1-terra"])
        again = self.discover({"names": ["gpt-6.2-sol"]}, register=True)
        self.assertEqual(again["registered"], [])
        self.assertEqual(rows, {r[0]: r for r in raw_rows(self.dbfile)})

    def test_bad_bodies_and_the_token(self):
        for body in ({}, {"names": []}, {"names": "gpt-6.2-sol"},
                     {"names": [3]}, {"names": [" "]}):
            with self.subTest(body=body):
                self.assertEqual(self.discover(body, 400, register=True)
                                 ["field"], "names")
        self.assertEqual(self.discover({"bogus": 1}, 400)["field"], "bogus")
        self.assertEqual(self.discover({"all": "yes"}, 400)["field"], "all")
        from pmtool import server
        resp, _ = self.request("POST", "/api/model-discover/codex", body={},
                               headers={server.TOKEN_HEADER: None})
        self.assertEqual(resp.status, 403)
        resp, _ = self.request("GET", "/api/model-discover/codex")
        self.assertIn(resp.status, (404, 405))
        self.assertEqual(self.fake.calls(), [])

    def test_no_codex_and_no_list(self):
        with mock.patch.dict(os.environ, {"PM_CODEX_BIN": os.path.join(
                self._tmp.name, "nowhere", "codex")}):
            data = self.discover()
        self.assertEqual(data["models"], [])
        self.assertTrue(data["error"].startswith(
            "the codex program is not on PATH"))
        self.assertTrue(data["summary"].startswith(codex_models.NO_LIST))
        with mock.patch.dict(os.environ, {"FAKE_DEBUG": "none"}):
            data = self.discover({"names": ["gpt-6.2-sol"]}, register=True)
        self.assertEqual((data["error"], data["registered"]),
                         (codex_models.NO_LIST, []))
        self.assertIn("exited 2", data["why"])
        with mock.patch.dict(os.environ, {"FAKE_DEBUG": "fail-refresh"}):
            data = self.discover()
        self.assertEqual(data["source"], "bundled")
        self.assertIn("from the catalog shipped with codex", data["summary"])

    def test_the_agent_guard_refuses_a_codex_found_from_a_temp_home(self):
        # No PM_CODEX_BIN: the codex first on PATH, with PM_DB in a temp
        # folder, is not the user's real setup.
        bindir = os.path.dirname(self.fake.path)
        env = {"PATH": bindir + os.pathsep + os.environ.get("PATH", "")}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("PM_CODEX_BIN")
            os.environ.pop("PM_ALLOW_REAL_AGENT", None)
            data = self.discover({"names": ["gpt-6.2-sol"]}, register=True)
            self.assertIn("pm did not start the real codex", data["error"])
            self.assertEqual(data["registered"], [])
            self.add("sol", "--preset", "codex", "--model-id", "gpt-6.2-sol")
            r = self.post("/api/models/sol/test", {})
            self.assertFalse(r["ok"])
            self.assertIn("pm did not start the real codex", r["error"])
        self.assertEqual(self.fake.calls(), [])

    def test_a_slow_codex_holds_one_request_not_the_server(self):
        with mock.patch.object(codex_models, "TIMEOUT", 1), \
                mock.patch.dict(os.environ, {"FAKE_DEBUG": "sleep"}):
            got = {}

            def slow():
                conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                                  timeout=30)
                from pmtool import server
                conn.request("POST", "/api/model-discover/codex", body="{}",
                             headers={"Host": self.host,
                                      server.TOKEN_HEADER:
                                      self.srv.write_token,
                                      "Content-Type": "application/json"})
                resp = conn.getresponse()
                got["status"], got["body"] = resp.status, json.loads(
                    resp.read())
                conn.close()
            t = threading.Thread(target=slow)
            started = time.monotonic()
            t.start()
            end = time.monotonic() + 10
            while not os.path.exists(self.fake.pids) and \
                    time.monotonic() < end:
                time.sleep(0.02)
            # While Codex sleeps: the board answers, a second discovery
            # is refused, nothing waits on the first.
            t0 = time.monotonic()
            self.get("/api/models")
            self.assertLess(time.monotonic() - t0, 1.0)
            busy = self.discover({}, 409)
            self.assertEqual(busy["error"],
                             "Codex is already being asked for its models; "
                             "wait for that answer")
            t.join(20)
            took = time.monotonic() - started
        self.assertEqual(got["status"], 200)
        self.assertEqual(got["body"]["error"], codex_models.NO_LIST)
        self.assertIn("did not end within 1 seconds", got["body"]["why"])
        self.assertLess(took, 8)
        # The lock is free again.
        self.assertEqual(len(self.discover()["models"]), 4)


class TestCodexTestRoute(CodexRouteCase):
    def test_program_version_login_and_catalog(self):
        self.add("sol", "--preset", "codex", "--model-id", "gpt-6.2-sol")
        r = self.post("/api/models/sol/test", {})
        self.assertEqual((r["ok"], r["runner"], r["codex"], r["version"],
                          r["login"], r["in_catalog"], r["catalog"]),
                         (True, "codex", self.fake.path, "codex-cli 0.172.0",
                          "logged in", True, "refreshed"))
        self.assertNotIn("status", r)  # no HTTP check
        self.add("old", "--preset", "codex", "--model-id", "gpt-5-codex")
        self.assertIs(self.post("/api/models/old/test", {})["in_catalog"],
                      False)
        self.add("dflt", "--preset", "codex")
        self.assertNotIn("in_catalog", self.post("/api/models/dflt/test", {}))
        with mock.patch.dict(os.environ, {"FAKE_LOGIN_RC": "1"}):
            r = self.post("/api/models/sol/test", {})
        self.assertEqual((r["ok"], r["login"]), (False, "not logged in"))
        self.assertEqual(r["error"], codex_preflight.NOT_LOGGED_IN % (
            "exited 1", "sol"))

    def test_an_http_model_keeps_the_http_check(self):
        self.add("local", "--provider", "openai-compatible", "--model-id",
                 "x", "--base-url", "http://127.0.0.1:9/v1")
        r = self.post("/api/models/local/test", {})
        self.assertFalse(r["ok"])
        self.assertIn("url", r)
        self.assertEqual(self.fake.calls(), [])


# ---------------------------------------------------------------- the page

class TestCodexFormStatic(unittest.TestCase):
    def test_words_and_size(self):
        js = board_files.read("settings-model-codex.js")
        self.assertIn(json.dumps(codex_sandbox.CONFINES), js)
        self.assertIn('"Codex (the codex program)"', js)
        self.assertIn("\"Find Codex's models\"", js)
        for name in ("settings-model-codex.js", "settings-model-form.js",
                     "settings-model-build.js", "settings-models.js"):
            with self.subTest(module=name):
                self.assertLessEqual(len(board_files.read(name)
                                         .splitlines()), 400)
                code = re.sub(r"(?m)^\s*//.*$", "", board_files.read(name))
                self.assertIsNone(re.search(
                    r"localStorage|sessionStorage|console\.", code))
        self.assertIn("settings-model-codex", board_files.features())

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("Find Codex's models", entry("model-form-codex-preset"))


# ---------------------------------------------------------------- network

from tests.test_lan import LanCase  # noqa: E402


class TestCodexStaysOnThisComputer(LanCase):
    """A device logged in over the network (pm serve --lan) can't start
    the codex program or make a model that runs one: the discovery routes
    (lan_rules.LOOPBACK_ONLY), and adding, changing or testing a model
    that runs the codex program or a command (LOOPBACK_ONLY_WHEN). On this
    computer every one of them works."""

    def setUp(self):
        super().setUp()
        self.fake = FakeCodex(self, self.tmp)
        from pmtool import model_registry
        conn = db.connect()
        try:
            model_registry.add(conn, "claude-api", provider="anthropic",
                               model_id="x", base_url="http://127.0.0.1:9")
            model_registry.add(conn, "sol", preset="codex",
                               model_id="gpt-6.2-sol")
            model_registry.add(conn, "runner-cmd", provider="command",
                               model_id="x", options={"command": "my-agent"})
        finally:
            conn.close()
        self.c = self.cookie()
        self.tok = self.page_token(self.c)

    def net(self, method, path, body=None):
        from pmtool import server
        resp, data = self.request(method, path, body, cookie=self.c, headers={
            server.TOKEN_HEADER: self.tok, "Origin": "http://" + self.host})
        return resp.status, json.loads(data or b"null")

    def here(self, method, path, body=None):
        from pmtool import server
        port = self.srv.port
        resp, data = self.request(method, path, body, port=port, headers={
            server.TOKEN_HEADER: self.srv.write_token})
        return resp.status, json.loads(data or b"null")

    REFUSED = (
        ("POST", "/api/model-discover/codex", {}),
        ("POST", "/api/model-discover/codex/register",
         {"names": ["gpt-6.2-astra"]}),
        ("POST", "/api/models", {"name": "c2", "preset": "codex"}),
        ("POST", "/api/models", {"name": "o2", "provider": "openai",
                                 "model_id": "gpt-x"}),
        ("POST", "/api/models", {"name": "k2", "provider": "command",
                                 "model_id": "x",
                                 "options": {"command": "run"}}),
        ("POST", "/api/models", {"name": "a2", "provider": "anthropic",
                                 "model_id": "x", "runner": "codex"}),
        ("POST", "/api/models/claude-api", {"runner": "codex"}),
        ("POST", "/api/models/claude-api", {"options": {"sandbox": "none"}}),
        ("POST", "/api/models/claude-api",
         {"options": {"command": "my-agent"}}),
        ("POST", "/api/models/sol", {"enabled": False}),
        ("POST", "/api/models/sol", {"options": {"sandbox": "read-only"}}),
        ("POST", "/api/models/runner-cmd", {"model_id": "y"}),
        ("POST", "/api/models/sol/test", {}),
    )

    def test_a_device_on_the_network_is_refused_each_one(self):
        from pmtool import lan_rules
        before = raw_rows(self.dbfile)
        for method, path, body in self.REFUSED:
            with self.subTest(path=path, body=body):
                st, out = self.net(method, path, body)
                self.assertEqual(st, 403, out)
                self.assertIn(out["error"], (lan_rules.PROGRAM_TEXT,
                                             lan_rules.DISCOVER_TEXT))
                self.assertIn("from this computer", out["error"])
        self.assertEqual(raw_rows(self.dbfile), before)
        self.assertEqual(self.fake.calls(), [])
        st, out = self.net("GET", "/api/models")
        self.assertEqual((st, out["this_computer"]), (200, False))

    def test_what_a_device_still_may_do(self):
        st, out = self.net("POST", "/api/models", {
            "name": "a3", "provider": "anthropic", "model_id": "x"})
        self.assertEqual(st, 201, out)
        st, out = self.net("POST", "/api/models/claude-api",
                           {"enabled": False})
        self.assertEqual(st, 200, out)
        st, out = self.net("POST", "/api/models/opus/test", {})
        self.assertEqual((st, out["ok"]), (200, True))
        self.assertEqual(self.fake.calls(), [])

    def test_on_this_computer_each_one_works(self):
        st, out = self.here("GET", "/api/models")
        self.assertEqual((st, out["this_computer"]), (200, True))
        for method, path, body in self.REFUSED:
            with self.subTest(path=path, body=body):
                st, out = self.here(method, path, body)
                self.assertIn(st, (200, 201), out)
        self.assertIn(["debug", "models"], self.fake.calls())

    def test_the_lists_name_them(self):
        from pmtool import lan_rules, routes
        whens = {(m, p) for m, p, _ in lan_rules.LOOPBACK_ONLY_WHEN}
        self.assertEqual(whens, {("POST", "models"),
                                 ("POST", "models/<name>"),
                                 ("POST", "models/<name>/test")})
        for m, p in whens:
            routes.find(m, p)
        for m, p in (("POST", "model-discover/codex"),
                     ("POST", "model-discover/codex/register")):
            self.assertIsNotNone(lan_rules.loopback_only_route(m, p))
            self.assertIsNotNone(routes.find(m, p).guard)
        self.assertTrue(lan_rules.runs_a_program({"provider": "openai"}))
        self.assertFalse(lan_rules.runs_a_program({"provider": "anthropic"}))
        self.assertFalse(lan_rules.runs_a_program({"provider": "openai",
                                                   "runner": "agent"}))


# ---------------------------------------------------------------- Chrome

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402

SLUGS = ("gpt-6.2-sol", "gpt-6.2-astra", "codex-default")


def _prepare(conn):
    from pmtool import model_registry
    model_registry.add(conn, "gpt-6.1-terra", provider="anthropic",
                       model_id="x")
    model_registry.add(conn, "trial-cli", provider="openai",
                       model_id="gpt-5-codex", runner="codex")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestCodexPresetInChrome(unittest.TestCase):
    """Keyboard only, from the Add a model button: choose Codex, read the
    full-access note, find Codex's models, register the new ones after the
    confirm (Escape first: Cancel), add a Codex model with no model id,
    and Test it; at 390 and 1440, light and dark."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=6, prepare=_prepare)
        tmp = cls.b.tmp
        bindir = os.path.join(tmp, "codex-bin")
        os.makedirs(bindir)
        cls.codex = os.path.join(bindir, "codex")
        with open(cls.codex, "w") as f:
            f.write(FAKE % {"python": sys.executable})
        os.chmod(cls.codex, 0o755)
        cls.calls = os.path.join(tmp, "codex-calls.jsonl")
        patch = mock.patch.dict(os.environ, {
            "PM_CODEX_BIN": cls.codex, "FAKE_CALLS": cls.calls,
            "FAKE_PIDS": os.path.join(tmp, "codex-pids.txt"),
            "FAKE_CATALOG": CATALOG, "FAKE_DEBUG": "ok",
            "FAKE_LOGIN_RC": "0"})
        patch.start()
        cls.addClassCleanup(patch.stop)

    def setUp(self):
        conn = db.connect(self.b.db_path)
        try:
            for name in SLUGS:
                conn.execute("DELETE FROM models WHERE name = ?", (name,))
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        calls = []
        if os.path.exists(self.calls):
            with open(self.calls) as f:
                calls = [json.loads(x) for x in f if x.strip()]
        self.assertNotIn("exec", [c[0] for c in calls if c])

    def model(self, name):
        conn = db.connect(self.b.db_path)
        try:
            from pmtool import models
            return models.get_model(conn, name)
        finally:
            conn.close()

    def press(self, k, shift=False):
        if k in ("ArrowRight", "ArrowDown"):
            vk = {"ArrowRight": 39, "ArrowDown": 40}[k]
            for t in ("rawKeyDown", "keyUp"):
                self.b.cdp.call("Input.dispatchKeyEvent", type=t, key=k,
                                code=k, windowsVirtualKeyCode=vk)
        else:
            self.b.key(k, shift=shift)

    def active(self, expr):
        return self.b.js("(a => !!(%s))(document.activeElement)" % expr)

    def tab_to(self, expr, limit=120):
        for _ in range(limit):
            if self.active(expr):
                return
            self.press("Tab")
        self.fail("Tab never reached: " + expr)

    def no_overflow(self, where):
        self.assertFalse(self.b.js(
            "document.documentElement.scrollWidth > innerWidth"),
            "horizontal overflow: " + where)

    def text(self, sel):
        return self.b.js("(n => n ? n.textContent : null)(document."
                         "querySelector(%s))" % json.dumps(sel))

    def flow(self, w, mode):
        b, tag = self.b, "%d-%s" % (w, mode)
        b.size(w, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": mode}])
        b.open("/settings/models?project=demo", rendered=False)
        b.wait("!!document.querySelector('.model-row')", 20)
        b.js("document.getElementById('model-add').focus(), 1")
        self.press("Enter")
        b.wait("document.activeElement && document.activeElement.name"
               " === 'mf-provider'")
        # OpenAI, then OpenAI-compatible, then Codex.
        self.press("ArrowRight")
        self.press("ArrowRight")
        self.assertTrue(self.active("a.value === 'codex' && a.checked"))
        note = ".model-form .mf-codex-note"
        b.wait("!document.querySelector(%r).hidden" % note)
        self.assertEqual(self.text(note), codex_sandbox.CONFINES)
        for gone in ("#mf-base_url", "#mf-key", "#mf-api_key_env"):
            self.assertFalse(b.js("!!document.querySelector(%r)"
                                  ".offsetParent" % gone), gone)
        self.assertTrue(b.js("document.querySelector('.model-form .primary')"
                             ".getAttribute('aria-describedby') === "
                             "'mf-codex-note'"))
        self.press("Tab")
        self.assertTrue(self.active("a.id === 'mf-name'"))
        b.cdp.call("Input.insertText", text="codex-default")
        self.press("Tab")
        self.assertTrue(self.active("a.id === 'mf-model_id'"))
        self.press("Tab")
        self.assertTrue(self.active("a.textContent === \"Find Codex's "
                                    "models\""))
        self.no_overflow(tag + " codex chosen")
        b.shot("codex-form-%s" % tag)

        self.press("Enter")
        b.wait("document.querySelectorAll('.mf-codex-row').length === 5", 20)
        self.assertTrue(self.active("a.textContent === \"Find Codex's "
                                    "models\""))
        rows = b.js("[...document.querySelectorAll('.mf-codex-row')].map(r =>"
                    " [r.dataset.state, r.querySelector('.mf-codex-state')"
                    ".textContent])")
        self.assertEqual(rows, [
            ["new", "new"], ["new", "new"],
            ["taken", "exists, not changed: the name gpt-6.1-terra is "
             "another model's"],
            ["invalid", "can't register: not a model name (1-64 letters, "
             "digits, '.', '_', ':' or '-')"],
            ["missing", "model id gpt-5-codex: not in Codex's catalog"]])
        self.assertTrue(self.text(".mf-codex-status").startswith(
            "Codex 0.172.0 (%s), catalog refreshed" % self.codex))
        self.no_overflow(tag + " found")
        b.shot("codex-found-%s" % tag)

        self.press("Tab")
        self.assertTrue(self.active("a.textContent === "
                                    "'Register 2 new models'"))
        self.press("Enter")
        self.assertTrue(self.active("a.textContent === 'Cancel'"))
        self.assertEqual(self.text(".mf-codex-confirm p"),
                         "Register gpt-6.2-sol and gpt-6.2-astra? Each runs "
                         "through Codex with your full file and network "
                         "access, and shows as unverified until a run on it "
                         "succeeds. Models you have are not changed.")
        b.shot("codex-confirm-%s" % tag)
        self.press("Escape")  # Cancel; the form stays open
        self.assertTrue(self.active("a.textContent === "
                                    "'Register 2 new models'"))
        self.assertTrue(b.js("!document.querySelector('.model-form-box "
                             ".model-form').closest('[hidden]')"))
        self.assertIsNone(self.model("gpt-6.2-sol"))
        self.press("Enter")
        self.press("Tab")
        self.assertTrue(self.active("a.textContent === 'Register 2 models'"))
        self.press("Enter")
        b.wait("/^Registered/.test(document.querySelector("
               "'.mf-codex-status').textContent)", 20)
        self.assertEqual(self.text(".mf-codex-status"),
                         "Registered gpt-6.2-sol and gpt-6.2-astra (runner "
                         "codex, sandbox none, unverified).")
        self.assertTrue(self.active("a.classList.contains("
                                    "'mf-codex-status')"))
        b.wait("!!document.querySelector('.model-row[data-model=\"gpt-6.2-sol"
               "\"]')", 10)
        m = self.model("gpt-6.2-sol")
        self.assertEqual((m["runner"], m["options"]["discovered"]["verified"]),
                         ("codex", False))
        self.assertIn("registered as gpt-6.2-sol", self.text(".mf-codex-row"))
        self.no_overflow(tag + " registered")
        b.shot("codex-registered-%s" % tag)

        # Save the Codex model with no model id.
        self.tab_to("a.classList.contains('primary') && "
                    "a.closest('.mf-actions')")
        self.press("Enter")
        b.wait("document.querySelector('.model-form .model-result')"
               ".textContent === 'Added codex-default.'", 10)
        m = self.model("codex-default")
        self.assertEqual((m["provider"], m["runner"], m["model_id"],
                          m["options"].get("sandbox")),
                         ("openai", "codex", "", "none"))
        # The form now edits it: Test checks the program and the login.
        self.tab_to("a.textContent === 'Test' && a.closest('.mf-actions')")
        self.press("Enter")
        b.wait("/^Works/.test(document.querySelector('.model-form "
               ".model-result').textContent)", 20)
        self.assertEqual(self.text(".model-form .model-result"),
                         "Works: codex-cli 0.172.0 at %s, logged in, no "
                         "model id: Codex uses its default" % self.codex)
        self.no_overflow(tag + " tested")
        b.shot("codex-tested-%s" % tag)
        # A registered one, from its row: in the catalog.
        self.press("Escape")
        self.tab_to("a.dataset.k === 'test:gpt-6.2-sol'")
        self.press("Enter")
        row = '.model-row[data-model="gpt-6.2-sol"]'
        b.wait("/Works/.test(document.querySelector(%r).textContent)" % row,
               20)
        self.assertIn("Works: codex-cli 0.172.0 at %s, logged in, its model "
                      "id is in Codex's catalog" % self.codex,
                      self.text(row))
        self.assertIn("Codex", self.text(row + " .model-provider"))
        self.assertIn("No key needed: uses the codex program's own login",
                      self.text(row))
        b.js("document.querySelector(%r).scrollIntoView({block: 'center'}),"
             " 1" % row)
        self.no_overflow(tag + " list")
        b.shot("codex-list-%s" % tag)

    def test_1440_light(self):
        self.flow(1440, "light")

    def test_1440_dark(self):
        self.flow(1440, "dark")

    def test_390_light(self):
        self.flow(390, "light")

    def test_390_dark(self):
        self.flow(390, "dark")

    def test_a_network_session_is_not_offered_what_is_refused(self):
        from pmtool import lan_rules
        b = self.b
        b.size(390, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": "dark"}])
        with mock.patch.object(lan_rules, "this_computer",
                               lambda req: False):
            b.open("/settings/models?project=demo", rendered=False)
            b.wait("!!document.querySelector('.model-row')", 20)
        b.js("document.getElementById('model-add').focus(), 1")
        self.press("Enter")
        b.wait("document.activeElement && document.activeElement.name"
               " === 'mf-provider'")
        self.assertTrue(self.active("a.value === 'anthropic' && a.checked"))
        off = b.js("[...document.querySelectorAll('input[name=mf-provider]')]"
                   ".filter(r => r.disabled).map(r => r.value)")
        self.assertEqual(sorted(off), ["codex", "command", "openai",
                                       "openai-compatible"])
        self.press("ArrowRight")  # disabled choices are skipped
        self.assertTrue(self.active("a.value === 'anthropic'"))
        line = ".model-form .mf-local-only"
        self.assertFalse(b.js("document.querySelector(%r).hidden" % line))
        self.assertIn("On this computer only", self.text(line))
        self.assertFalse(b.js("!!document.querySelector('.model-form "
                              ".mf-codex-note').offsetParent"))
        self.no_overflow("390-dark network form")
        b.shot("codex-network-form-390-dark")
        self.press("Escape")
        trial = '.model-row[data-model="trial-cli"]'
        self.assertTrue(b.js("document.querySelector(%r).querySelector("
                             "'[data-k=\"test:trial-cli\"]').disabled"
                             % trial))
        self.assertTrue(b.js("document.querySelector(%r).querySelector("
                             "'input[type=checkbox]').disabled" % trial))
        self.assertIn("Changed and tested on this computer only: it runs "
                      "the codex program.", self.text(trial))
        b.js("document.querySelector(%r).scrollIntoView({block: 'center'}), 1"
             % trial)
        b.shot("codex-network-list-390-dark")
        # Its form: Save and Test are off, the Codex choice stays shown.
        b.js("document.querySelector('[data-k=\"edit:trial-cli\"]')"
             ".focus(), 1")
        self.press("Enter")
        b.wait("document.querySelector('.model-form h4').textContent === "
               "'Edit trial-cli'")
        self.assertTrue(b.js("document.querySelector('.model-form "
                             ".primary').disabled"))
        self.assertTrue(b.js("[...document.querySelectorAll('.mf-actions "
                             "button')].find(n => n.textContent === 'Test')"
                             ".disabled"))
        self.assertTrue(b.js("[...document.querySelectorAll('.model-form "
                             "button')].find(n => n.textContent === "
                             "\"Find Codex's models\").disabled"))
        self.press("Escape")

    def test_no_list_and_not_logged_in_say_so(self):
        b = self.b
        b.size(1440, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": "light"}])
        b.open("/settings/models?project=demo", rendered=False)
        b.wait("!!document.querySelector('.model-row')", 20)
        b.js("document.getElementById('model-add').focus(), 1")
        self.press("Enter")
        b.wait("document.activeElement && document.activeElement.name"
               " === 'mf-provider'")
        self.press("ArrowRight")
        self.press("ArrowRight")
        self.tab_to("a.textContent === \"Find Codex's models\"")
        with mock.patch.dict(os.environ, {"FAKE_DEBUG": "none",
                                          "FAKE_LOGIN_RC": "1"}):
            self.press("Enter")
            alert = ".mf-codex-find .field-error"
            b.wait("!document.querySelector(%r).hidden" % alert, 20)
            self.assertEqual(self.text(alert), "Codex 0.172.0 (%s): Codex "
                             "did not give a model list (`codex debug models`"
                             " exited 2; `codex debug models --bundled` "
                             "exited 2)" % self.codex)
            self.assertTrue(self.active("a.textContent === \"Find Codex's "
                                        "models\""))
            self.assertTrue(b.js("document.querySelector('.mf-codex-list')"
                                 ".hidden"))
            b.shot("codex-no-list-1440-light")
            self.press("Escape")
            self.tab_to("a.dataset.k === 'test:trial-cli'")
            self.press("Enter")
            row = '.model-row[data-model="trial-cli"]'
            b.wait("/Failed/.test(document.querySelector(%r).textContent)"
                   % row, 20)
        self.assertIn("Failed: codex-cli 0.172.0 at %s, not logged in, "
                      "Codex did not give a model list" % self.codex,
                      self.text(row))
        self.assertIn(codex_preflight.NOT_LOGGED_IN % ("exited 1",
                                                       "trial-cli"),
                      self.text(row))
        b.shot("codex-not-logged-in-1440-light")


if __name__ == "__main__":
    unittest.main()
