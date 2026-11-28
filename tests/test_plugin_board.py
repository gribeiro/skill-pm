"""Plugins on the board server: /api/plugins, the Settings toggle, plugin
routes under /api/x/<plugin>/, plugin files under /x/<plugin>/ and the
board modules (pmtool/plugins/board.py, pmtool/routes/plugins.py,
static/plugins*.js).

Each test runs a real BoardServer on port 0 over a temp PM_DB/PM_HOME with
sample plugins in the temp user dir, and talks HTTP to it. Serving
/x/<plugin>/ files goes through the hook at the top of
server.BoardHandler._static (docs/plugins/core-wiring.md, patch 1).
"""

import http.client
import inspect
import json
import os
import re
import threading
from unittest import mock

from pmtool import db, routes, server
from pmtool.plugins import board as plugin_board
from pmtool.plugins import boot
from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod
from tests import board_files, server_threads
from tests.test_plugin_support import PluginTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The lines of core-wiring.md's patch 1, as they stand in server._static.
STATIC_HOOK = ("        from pmtool.plugins import board as plugin_board\n"
               "        if plugin_board.serve_static(self, path):\n"
               "            return\n")


def read_doc(name):
    with open(os.path.join(ROOT, "docs", "plugins", name),
              encoding="utf-8") as f:
        return f.read()


DEMO_CODE = """
from pmtool import db

def setup(api):
    api.route("GET", "", lambda req: {"root": True})
    api.route("GET", "status", lambda req: {
        "plugin": req.plugin.name, "query": req.query, "parts": req.parts})
    api.route("GET", "tasks/{slug}", lambda req: {
        "slug": req.params["slug"],
        "projects": [r[0] for r in req.conn.execute(
            "SELECT name FROM projects ORDER BY name")]})
    api.route("POST", "echo", lambda req: (201, {"body": req.body}))
    api.route("PUT", "echo", lambda req: {"put": req.body})

    def boom(req):
        raise RuntimeError("kaboom secret detail")
    api.route("GET", "boom", boom)

    def bye(req):
        raise SystemExit(3)
    api.route("GET", "exit", bye)
    api.route("GET", "bad", lambda req: object())
    api.route("GET", "badtuple", lambda req: (200, 1, 2))

    def missing(req):
        raise KeyError("no such widget")
    api.route("GET", "missing", missing)

    def invalid(req):
        raise ValueError("widget size must be positive")
    api.route("GET", "invalid", invalid)

    def unmounted():
        with open(MARK, "a") as f:
            f.write("unmounted")
    api.on_unmount(unmounted)
"""

DEMO_ROUTES = [{"method": m, "path": p} for m, p in (
    ("GET", ""), ("GET", "status"), ("GET", "tasks/{slug}"), ("POST", "echo"),
    ("PUT", "echo"), ("GET", "boom"), ("GET", "exit"), ("GET", "bad"),
    ("GET", "badtuple"), ("GET", "missing"), ("GET", "invalid"))]

DEMO_JS = "export function mount(board) { return function () {}; }\n"
DEMO_CSS = '[data-plugin="demo"] { color: var(--fg); }\n'


class BoardPluginTestCase(PluginTestCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(boot.reset)
        conn = db.connect()
        db.upsert_project(conn, "alpha", base="main")
        db.add_task(conn, "alpha", "api", "Build the API")
        conn.close()
        patch = mock.patch.object(boot, "SYNC_INTERVAL", 0)
        patch.start()
        self.addCleanup(patch.stop)
        self.srv = server.BoardServer("127.0.0.1", 0)
        self.srv.quiet = True
        self.port = self.srv.port
        self.host = "127.0.0.1:%d" % self.port
        requests = server_threads.track(self.srv)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()

        def stop():
            self.srv.shutdown()
            self.srv.server_close()
            t.join(5)
            # A request's after-response plugin sync may still be writing
            # in the temp dir (tests/server_threads.py).
            self.assertEqual(server_threads.join(requests), [])
        self.addCleanup(stop)

    # ------------------------------------------------------------ helpers

    def demo(self, enable=True):
        code = "MARK = %r\n" % os.path.join(self.marks, "demo") + DEMO_CODE
        root = self.plugin("demo", code, provides={
            "routes": DEMO_ROUTES, "static": ["demo.js", "sub/more.js"],
            "css": ["demo.css"]}, files={
            "static/demo.js": DEMO_JS, "static/sub/more.js": DEMO_JS,
            "static/demo.css": DEMO_CSS,
            "static/secret.js": "export var secret = 1;\n",
            "static/notes.txt": "not declared\n"})
        if enable:
            self.enable(root)
        return root

    def enable(self, root, origin="user"):
        conn = db.connect()
        try:
            state_mod.enable(conn, manifest_mod.load(root, origin))
        finally:
            conn.close()

    def disable(self, name):
        conn = db.connect()
        try:
            state_mod.disable(conn, name)
        finally:
            conn.close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.putrequest(method, path, skip_host=True,
                        skip_accept_encoding=True)
        hdrs = {"Host": self.host}
        if method != "GET":
            hdrs["X-PM-Token"] = self.srv.write_token
        hdrs.update(headers or {})
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        if body is not None:
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("Content-Length", str(len(body)))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders()
        if body is not None:
            conn.send(body)
        resp = conn.getresponse()
        return resp, resp.read()

    def json(self, method, path, status=200, **kw):
        resp, data = self.request(method, path, **kw)
        self.assertEqual(resp.status, status, data)
        self.assertTrue(resp.getheader("Content-Type").startswith(
            "application/json"), resp.getheader("Content-Type"))
        return json.loads(data)

    def rows(self):
        return {p["name"]: p for p in
                self.json("GET", "/api/plugins")["plugins"]}


class TestPluginList(BoardPluginTestCase):
    def test_payload(self):
        self.demo()
        self.plugin("idle", "def setup(api): pass\n")
        self.enable(self.plugin("dies",
                                "def setup(api): raise RuntimeError('no')\n"))
        rows = self.rows()
        self.assertEqual(sorted(rows), ["demo", "dies", "idle"])
        d = rows["demo"]
        self.assertEqual((d["version"], d["origin"], d["enabled"], d["status"],
                          d["error"]), ("1.0.0", "user", True, "mounted", None))
        self.assertEqual(d["modules"], ["/x/demo/demo.js", "/x/demo/sub/more.js"])
        self.assertEqual(d["css"], ["/x/demo/demo.css"])
        self.assertEqual(d["description"], "test plugin demo")
        i = rows["idle"]
        self.assertEqual((i["enabled"], i["status"], i["can_enable"],
                          i["modules"]), (False, "available", True, []))
        f = rows["dies"]
        self.assertEqual((f["enabled"], f["status"]), (True, "failed"))
        self.assertIn("RuntimeError: no", f["error"])
        self.assertEqual(f["modules"], [])

    def test_safe_mode(self):
        self.demo()
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            self.assertEqual(self.json("GET", "/api/plugins"),
                             {"plugins": [], "safe_mode": True})
            self.json("GET", "/api/x/demo/status", 404)
            self.assertEqual(self.request("GET", "/x/demo/demo.js")[0].status,
                             404)
            self.json("PUT", "/api/plugins/demo", 400, body={"enabled": True})
        self.assertIsNone(boot.kernel())

    def test_routes_are_registered_and_documented(self):
        paths = {(r.method, r.path) for r in routes.table()
                 if r.module == "pmtool.routes.plugins"}
        self.assertIn(("GET", "plugins"), paths)
        self.assertIn(("PUT", "plugins/<name>"), paths)
        for depth in range(plugin_board.MAX_DEPTH + 1):
            p = "x/<plugin>" + "".join("/<p%d>" % i for i in range(1, depth + 1))
            for m in ("GET", "POST", "PUT"):
                self.assertIn((m, p), paths)
        self.assertRegex(server.__doc__, r"(?m)^    GET +/api/x/<plugin> ")
        from pmtool.routes import plugins as route_mod
        self.assertEqual(route_mod.MAX_DEPTH, plugin_board.MAX_DEPTH)


class TestPluginRoutes(BoardPluginTestCase):
    def test_dispatch(self):
        self.demo()
        self.assertEqual(self.json("GET", "/api/x/demo"), {"root": True})
        self.assertEqual(self.json("GET", "/api/x/demo/"), {"root": True})
        self.assertEqual(self.json("GET", "/api/x/demo/status?a=1&a=2&b="),
                         {"plugin": "demo", "query": {"a": "2", "b": ""},
                          "parts": ["status"]})
        self.assertEqual(self.json("GET", "/api/x/demo/tasks/fix%20it"),
                         {"slug": "fix it", "projects": ["alpha"]})
        self.assertEqual(self.json("POST", "/api/x/demo/echo", 201,
                                   body={"n": 1}), {"body": {"n": 1}})
        self.assertEqual(self.json("PUT", "/api/x/demo/echo", body={"n": 2}),
                         {"put": {"n": 2}})
        self.assertIn("no route",
                      self.json("GET", "/api/x/demo/nothing", 404)["error"])
        self.json("GET", "/api/x/demo/a/b/c/d/e/f", 404)
        self.json("GET", "/api/x/other/status", 404)
        self.json("GET", "/api/x/Demo/status", 404)
        resp, data = self.request("PUT", "/api/x/demo/status", body={})
        self.assertEqual(resp.status, 405, data)
        self.assertEqual(resp.getheader("Allow"), "GET, HEAD")
        resp, _ = self.request("HEAD", "/api/x/demo/status")
        self.assertEqual(resp.status, 200)
        # Core routes are untouched.
        self.assertIn("projects", self.json("GET", "/api/projects"))

    def test_write_guards(self):
        self.demo()
        url = "/api/x/demo/echo"
        self.json("POST", url, 403, body={},
                  headers={"Origin": "http://evil.example"})
        self.json("POST", url, 201, body={},
                  headers={"Origin": "http://" + self.host})
        self.json("POST", url, 415, body=b"x",
                  headers={"Content-Type": "text/plain"})
        self.json("POST", url, 400, body=b"[1]")
        with mock.patch.object(plugin_board, "is_loopback",
                               return_value=False):
            self.json("POST", url, 403, body={})
            self.json("PUT", url, 403, body={})
            self.json("GET", "/api/x/demo/status")  # reads stay open
        self.assertTrue(plugin_board.is_loopback(("127.0.0.1", 1)))
        self.assertTrue(plugin_board.is_loopback(("::ffff:127.0.0.1", 1)))
        self.assertFalse(plugin_board.is_loopback(("192.168.1.5", 1)))
        self.assertFalse(plugin_board.is_loopback(None))

    def test_a_failing_route_is_a_500_and_nothing_else_breaks(self):
        self.demo()
        for path in ("boom", "exit", "bad", "badtuple"):
            with self.subTest(path=path):
                body = self.json("GET", "/api/x/demo/" + path, 500)
                self.assertEqual(body["plugin"], "demo")
                self.assertIn("plugin demo failed in route GET /" + path,
                              body["error"])
                self.assertNotIn("kaboom", body["error"])
        # User errors map as for core routes.
        self.assertIn("no such widget",
                      self.json("GET", "/api/x/demo/missing", 404)["error"])
        self.assertIn("positive",
                      self.json("GET", "/api/x/demo/invalid", 400)["error"])
        # The same plugin, other plugins' routes and the core keep working.
        self.assertEqual(self.json("GET", "/api/x/demo"), {"root": True})
        self.assertIn("projects", self.json("GET", "/api/projects"))
        self.assertIn("kaboom secret detail", self.read_log())
        row = self.rows()["demo"]
        self.assertEqual(row["status"], "mounted")
        self.assertIn("route GET /", row["error"])


class TestPluginStatic(BoardPluginTestCase):
    def test_declared_files_with_their_types(self):
        self.demo()
        for path, ctype, text in (
                ("/x/demo/demo.js", "text/javascript; charset=utf-8", DEMO_JS),
                ("/x/demo/sub/more.js?v=1.0.0", "text/javascript; charset=utf-8",
                 DEMO_JS),
                ("/x/demo/demo.css", "text/css; charset=utf-8", DEMO_CSS)):
            with self.subTest(path=path):
                resp, data = self.request("GET", path)
                self.assertEqual(resp.status, 200, data)
                self.assertEqual(resp.getheader("Content-Type"), ctype)
                self.assertEqual(resp.getheader("X-Content-Type-Options"),
                                 "nosniff")
                self.assertIn("default-src 'self'",
                              resp.getheader("Content-Security-Policy"))
                self.assertEqual(data.decode(), text)
                resp, data = self.request("HEAD", path)
                self.assertEqual((resp.status, data), (200, b""))

    def test_refused_paths(self):
        root = self.demo()
        outside = os.path.join(self.tmp, "outside.js")
        with open(outside, "w") as f:
            f.write("export var stolen = 1;\n")
        self.request("GET", "/api/plugins")  # mounted
        os.unlink(os.path.join(root, "static", "demo.css"))
        os.symlink(outside, os.path.join(root, "static", "demo.css"))
        for path in ("/x/demo/secret.js",          # exists, not declared
                     "/x/demo/notes.txt",
                     "/x/demo/plugin.py",
                     "/x/demo/pm-plugin.json",
                     "/x/demo/../demo/demo.js",
                     "/x/demo/sub/../demo.js",
                     "/x/demo/%2e%2e/plugin.py",
                     "/x/demo/%2e%2e%2fplugin.py",
                     "/x/demo/sub%2fmore.js",        # encoded separator
                     "/x/demo/./demo.js",
                     "/x/demo//demo.js",
                     "/x/demo/demo.js%00",
                     "/x/demo/demo.css",             # now a symlink out
                     "/x/demo/",
                     "/x/demo",
                     "/x/",
                     "/x/other/demo.js",
                     "/x/Demo/demo.js",
                     "/x/demo/app.js"):
            with self.subTest(path=path):
                resp, data = self.request("GET", path)
                self.assertEqual(resp.status, 404, data)
                self.assertNotIn(b"stolen", data)
        # A plugin can't shadow the board's own files.
        resp, data = self.request("GET", "/app.js")
        self.assertEqual(resp.status, 200)
        self.assertNotIn(b"mount(board)", data)
        resp, _ = self.request("POST", "/x/demo/demo.js", body={})
        self.assertEqual(resp.status, 404)

    def test_not_mounted_not_served(self):
        self.demo(enable=False)
        resp, _ = self.request("GET", "/x/demo/demo.js")
        self.assertEqual(resp.status, 404)


class TestUnmount(BoardPluginTestCase):
    def test_disable_removes_routes_and_files(self):
        self.demo()
        self.assertEqual(self.json("GET", "/api/x/demo"), {"root": True})
        self.assertEqual(self.request("GET", "/x/demo/demo.js")[0].status, 200)
        self.disable("demo")
        row = self.rows()["demo"]  # the list forces a sync
        self.assertEqual((row["enabled"], row["status"], row["modules"],
                          row["css"]), (False, "disabled", [], []))
        self.assertTrue(self.marked("demo"))  # on_unmount ran
        self.json("GET", "/api/x/demo", 404)
        self.json("POST", "/api/x/demo/echo", 404, body={})
        self.assertEqual(self.request("GET", "/x/demo/demo.js")[0].status, 404)

    def test_routes_follow_the_state_without_the_list(self):
        root = self.demo(enable=False)
        self.json("GET", "/api/x/demo", 404)
        self.enable(root)
        self.assertEqual(self.json("GET", "/api/x/demo"), {"root": True})
        self.disable("demo")
        self.json("GET", "/api/x/demo", 404)


class TestSettingsToggle(BoardPluginTestCase):
    def put(self, name, body, status=200, **kw):
        return self.json("PUT", "/api/plugins/" + name, status, body=body, **kw)

    def test_enable_and_disable(self):
        self.demo(enable=False)
        out = self.put("demo", {"enabled": True})
        self.assertEqual((out["plugin"], out["enabled"], out["changed"]),
                         ("demo", True, ["demo"]))
        row = {p["name"]: p for p in out["plugins"]}["demo"]
        self.assertEqual((row["enabled"], row["status"]), (True, "mounted"))
        self.assertEqual(self.json("GET", "/api/x/demo"), {"root": True})
        st = state_mod.read()
        self.assertEqual(st.enabled["demo"]["digest"],
                         state_mod.digest(os.path.join(self.user, "demo")))
        out = self.put("demo", {"enabled": False})
        self.assertEqual(out["changed"], ["demo"])
        self.assertEqual(self.rows()["demo"]["status"], "disabled")
        self.json("GET", "/api/x/demo", 404)
        # Re-enabling keeps the pin (no new record needed).
        pinned = state_mod.read().enabled["demo"]
        self.put("demo", {"enabled": True})
        self.assertEqual(state_mod.read().enabled["demo"], pinned)
        self.assertEqual(self.rows()["demo"]["status"], "mounted")

    def test_dependencies(self):
        self.plugin("base", "def setup(api): pass\n")
        self.plugin("child", "def setup(api): pass\n",
                    requires={"base": ">=1.0"})
        out = self.put("child", {"enabled": True})
        self.assertEqual(out["changed"], ["base", "child"])
        rows = self.rows()
        self.assertEqual((rows["base"]["status"], rows["child"]["status"]),
                         ("mounted", "mounted"))
        out = self.put("base", {"enabled": False})
        self.assertEqual(out["changed"], ["child", "base"])
        rows = self.rows()
        self.assertEqual((rows["base"]["enabled"], rows["child"]["enabled"]),
                         (False, False))
        self.plugin("needy", "def setup(api): pass\n",
                    requires={"absent": ">=1.0"})
        self.assertIn("absent", self.put("needy", {"enabled": True},
                                         400)["error"])
        self.plugin("picky", "def setup(api): pass\n",
                    requires={"base": ">=2.0"})
        self.assertIn("base >=2.0", self.put("picky", {"enabled": True},
                                             400)["error"])

    def test_changed_files_need_the_cli(self):
        root = self.demo()
        self.put("demo", {"enabled": False})
        with open(os.path.join(root, "static", "demo.js"), "a") as f:
            f.write("// new code\n")
        err = self.put("demo", {"enabled": True}, 400)["error"]
        self.assertIn("pm plugin enable demo", err)
        row = self.rows()["demo"]
        self.assertFalse(row["can_enable"])
        self.assertIn("files changed", row["enable_note"])
        self.json("GET", "/api/x/demo", 404)

    def test_guards_and_bad_requests(self):
        self.demo(enable=False)
        self.put("demo", {"enabled": True}, 403,
                 headers={"Origin": "http://evil.example"})
        with mock.patch.object(plugin_board, "is_loopback",
                               return_value=False):
            self.put("demo", {"enabled": True}, 403)
        self.assertNotIn("demo", state_mod.read().enabled)
        self.put("demo", {"enabled": "yes"}, 400)
        self.put("demo", {}, 400)
        self.put("demo", {"enabled": True, "origin": "user"}, 400)
        self.put("nope", {"enabled": True}, 404)
        self.json("PUT", "/api/plugins/demo", 415, body=b"x",
                  headers={"Content-Type": "text/plain"})
        self.assertNotIn("demo", state_mod.read().enabled)

    def test_invalid_plugins_cannot_be_enabled(self):
        self.plugin("broken", raw="{not json")
        row = self.rows()["broken"]
        self.assertEqual((row["status"], row["can_enable"]), ("invalid", False))
        self.put("broken", {"enabled": True}, 400)


class TestBoardModules(BoardPluginTestCase):
    def test_modules_are_part_of_the_board(self):
        feats = board_files.features()
        self.assertEqual(feats["plugins"][:2], ("plugins.js", 900))
        self.assertEqual(feats["plugins-settings"][:2],
                         ("plugins-settings.js", 901))
        for name in ("plugins.js", "plugins-settings.js"):
            js = board_files.read(name)
            self.assertTrue(js.startswith("// PM local board: "), name)
            self.assertNotIn("innerHTML", js)
            self.assertNotIn("eval(", js)
            resp, _ = self.request("GET", "/" + name)
            self.assertEqual(resp.status, 200)
        self.assertIn("/css/250-plugins.css", board_files.page())
        self.assertIn(".plugins-banner", board_files.css())

    def test_loader_guards_plugin_code(self):
        js = board_files.read("plugins.js")
        # The import itself, its rejection and mount() are each caught.
        self.assertRegex(js, r"try \{ pending = import\(")
        self.assertRegex(js, r"reportPluginError\(p\.name, \"loading \" \+ url, e\)")
        self.assertIn('guard(p.name, "mount()"', js)
        # Every board.* hook a plugin can register is documented at the top
        # and in the design doc.
        doc = read_doc("design.md")
        for hook in ("api", "onEvents", "command", "shortcut",
                     "detailSection", "cardChip", "sprintStrip", "onRender",
                     "refresh", "settingsSection"):
            with self.subTest(hook=hook):
                self.assertRegex(js, r"//   board\.%s\b" % hook)
                self.assertRegex(js, r"\n    %s: function" % hook)
                self.assertIn("board.%s(" % hook, doc)

    def test_settings_page_lists_plugins(self):
        js = board_files.read("plugins-settings.js")
        self.assertIn('settingsSection({ id: "plugins"', js)
        self.assertIn('api("PUT", "/api/plugins/" + enc(name)', js)
        resp, _ = self.request("GET", "/settings/plugins")
        self.assertEqual(resp.status, 200)


class TestCoreWiringDoc(PluginTestCase):
    def test_patch_1_is_applied(self):
        doc = read_doc("core-wiring.md")
        self.assertIn("## Patch 1: serve `/x/<plugin>/...` (applied)", doc)
        self.assertIn("from pmtool.plugins import board as plugin_board", doc)
        self.assertIn("if plugin_board.serve_static(self, path):", doc)
        self.assertTrue(re.search(r"def _static\(self, path\):", doc))
        # The hook is the first thing server._static does.
        src = inspect.getsource(server.BoardHandler._static)
        body = src.split("\n", 1)[1]
        self.assertTrue(body.startswith(STATIC_HOOK), src)
        # Patch 2 (the reserved plugins. pref namespace) is applied: the doc
        # says so and describes the code as it is.
        self.assertIn("## Patch 2: reserve the `plugins.` pref namespace "
                      "(applied)", doc)
        from pmtool import prefs
        self.assertEqual(prefs.RESERVED_PREFIX, "plugins.")
        self.assertIn("`check_writable(key)`", doc)
        self.assertIn("**403**", doc)

    def test_kernel_urls_match_the_board(self):
        from pmtool.plugins import api as api_mod
        self.assertEqual(api_mod.static_url("demo", "sub/a b.js"),
                         "/x/demo/sub/a%20b.js")
        self.assertIs(plugin_board.static_url, api_mod.static_url)
