"""The built-in plugins ``burnup`` and ``gitlinks``
(pmtool/plugins/builtin/): default-enabled board features served by a real
BoardServer from the real built-in directory.

Enabled (the default, with no enable record and no trust step) their API
answers equal what the libraries compute (``pmtool.burnup``,
``pmtool.gitlinks``), and their board modules and stylesheets are listed in
``GET /api/plugins`` and served with the right types. Disabled (through
``pmtool.plugins.state`` or the Settings toggle) or in safe mode
(``PM_NO_PLUGINS=1``) their routes and files are 404 and they leave the
list, while the rest of the board keeps working.
"""

import json
import os
from unittest import mock

from pmtool import burnup, db, gitlinks
from pmtool.plugins import boot
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import manifest as manifest_mod
from pmtool.plugins import state as state_mod
from tests.test_gitops import commit, git, init_repo
from tests.test_plugin_board import BoardPluginTestCase
from tests.test_plugin_support import REAL_BUILTIN_DIR, PluginTestCase, make_plugin

FILES = {"burnup": {"modules": ["/x/burnup/burnup.js"],
                    "css": ["/x/burnup/burnup.css"]},
         "gitlinks": {"modules": ["/x/gitlinks/code.js"],
                      "css": ["/x/gitlinks/code.css"]}}
JS = "text/javascript; charset=utf-8"
CSS = "text/css; charset=utf-8"


def roundtrip(value):
    return json.loads(json.dumps(value))


class BuiltinTestCase(BoardPluginTestCase):
    def setUp(self):
        super().setUp()
        # The server's kernel is made on the first plugin request, so it
        # sees the real built-ins.
        for patch in (mock.patch.object(kernel_mod, "BUILTIN_DIR",
                                        REAL_BUILTIN_DIR),
                      mock.patch.dict(os.environ, {
                          "GIT_CONFIG_GLOBAL": os.devnull,
                          "GIT_CONFIG_NOSYSTEM": "1",
                          "GIT_TERMINAL_PROMPT": "0"})):
            patch.start()
            self.addCleanup(patch.stop)
        gitlinks.clear_cache()
        self.addCleanup(gitlinks.clear_cache)
        conn = db.connect()
        try:
            # A closed sprint (its series no longer moves with the clock)
            # and an active one.
            db.add_sprint(conn, "alpha", "S1")
            db.add_sprint(conn, "alpha", "S2")
            db.update_task(conn, "alpha", "api", sprint="S1")
            db.start_sprint(conn, "alpha", "S1")
            db.update_task(conn, "alpha", "api", status="in_progress")
            db.add_task(conn, "alpha", "ui", "Build the UI")
            db.update_task(conn, "alpha", "ui", sprint="S1")
            db.close_sprint(conn, "alpha", "S1", carry_to="S2")
            db.start_sprint(conn, "alpha", "S2")
        finally:
            conn.close()
        # The project's repository (named after the project): pm/api has
        # two commits not on main.
        self.git_repo = r = init_repo(os.path.join(self.tmp, "alpha"))
        commit(r, "README", "hello\n", "Initial commit")
        git(r, "checkout", "-q", "-b", "pm/api")
        commit(r, "api.txt", "one\n", "Add api")
        commit(r, "api.txt", "one\ntwo\n", "Extend api")
        git(r, "checkout", "-q", "main")
        self.srv.repo_hint = r

    # ------------------------------------------------------------ helpers

    def status(self, path):
        return self.request("GET", path)[0].status

    def expected_burnup(self, sprint):
        conn = db.connect()
        try:
            return roundtrip(burnup.burnup(conn, "alpha", sprint))
        finally:
            conn.close()

    def expected_code(self, *parts):
        conn = db.connect()
        try:
            return roundtrip(gitlinks.api(conn, ["code"] + list(parts),
                                          self.git_repo))
        finally:
            conn.close()

    def assert_on(self, name):
        row = self.rows()[name]
        self.assertEqual((row["origin"], row["enabled"], row["status"]),
                         ("builtin", True, "mounted"))
        self.assertEqual({"modules": row["modules"], "css": row["css"]},
                         FILES[name])
        for url in FILES[name]["modules"] + FILES[name]["css"]:
            resp, data = self.request("GET", url)
            self.assertEqual(resp.status, 200, url)
            self.assertEqual(resp.getheader("Content-Type"),
                             JS if url.endswith(".js") else CSS)
            self.assertTrue(data)

    def assert_off(self, name, status="disabled"):
        row = self.rows()[name]
        self.assertEqual((row["enabled"], row["status"], row["modules"],
                          row["css"]), (False, status, [], []))
        for path in ({"burnup": ["/api/x/burnup?project=alpha&sprint=S1"],
                      "gitlinks": ["/api/x/gitlinks/alpha",
                                   "/api/x/gitlinks/alpha/api"]}[name]
                     + FILES[name]["modules"] + FILES[name]["css"]):
            self.assertEqual(self.status(path), 404, path)

    def assert_board_works(self):
        for path in ("/", "/modules.js", "/app.js", "/sprint.js",
                     "/board.js", "/detail.js", "/plugins.js",
                     "/settings/plugins"):
            self.assertEqual(self.status(path), 200, path)
        self.assertIn("projects", self.json("GET", "/api/projects"))
        self.assertIn("totals", self.json("GET",
                                          "/api/stats?project=alpha"))
        self.assertTrue(self.json("GET", "/api/tasks?project=alpha"))
        # The page and the core modules never load the plugins' files
        # themselves (plugins.js does, from GET /api/plugins).
        for path in ("/", "/modules.js", "/sprint.js", "/board.js",
                     "/detail.js"):
            body = self.request("GET", path)[1]
            for f in (b"burnup.js", b"code.js", b"burnup.css", b"code.css",
                      b"/api/burnup", b"/api/code"):
                self.assertNotIn(f, body, path)


class TestEnabledByDefault(BuiltinTestCase):
    def test_listed_served_and_trusted_by_origin(self):
        for name in ("burnup", "gitlinks"):
            with self.subTest(plugin=name):
                self.assert_on(name)
        # No enable record and no trust step: built-ins are trusted by
        # origin. The hooks bridge stays off.
        self.assertEqual(state_mod.read().enabled, {})
        self.assertEqual(self.rows()["hooks-bridge"]["status"], "available")
        self.assert_board_works()

    def test_burnup_answers_as_the_library(self):
        data = self.json("GET", "/api/x/burnup?project=alpha&sprint=S1")
        self.assertEqual(data, self.expected_burnup("S1"))
        self.assertEqual((data["sprint"], data["status"]), ("S1", "closed"))
        self.assertEqual(data["totals"],
                         {"scope": 2, "started": 1, "completed": 0})
        # The default is the active sprint (its end is "now", so compare
        # what doesn't move).
        for q in ("", "&sprint=", "&sprint=%20"):
            got = self.json("GET", "/api/x/burnup?project=alpha" + q)
            want = self.expected_burnup(None)
            self.assertEqual((got["sprint"], got["status"], got["start"],
                              got["totals"]),
                             (want["sprint"], want["status"], want["start"],
                              want["totals"]))
        # The trailing slash board.api() adds is the same route.
        self.assertEqual(self.json("GET",
                                   "/api/x/burnup/?project=alpha&sprint=S1"),
                         data)
        # Errors keep their statuses and messages.
        for q, status in (("", 400), ("?project=ghost", 404),
                          ("?project=alpha&sprint=nope", 404),
                          ("?project=alpha&sprint=all", 400),
                          ("?project=beta", 404)):
            with self.subTest(q=q):
                self.assertIn("error", self.json("GET", "/api/x/burnup" + q,
                                                 status))
        self.assertIn("burnup needs a project",
                      self.json("GET", "/api/x/burnup", 400)["error"])
        self.json("GET", "/api/x/burnup/alpha", 404)
        resp, _ = self.request("POST", "/api/x/burnup?project=alpha", body={})
        self.assertEqual(resp.status, 405)
        self.assertEqual(resp.getheader("Allow"), "GET, HEAD")

    def test_gitlinks_answers_as_the_library(self):
        cards = self.json("GET", "/api/x/gitlinks/alpha")
        self.assertEqual(cards, self.expected_code("alpha"))
        self.assertTrue(cards["available"])
        self.assertEqual(cards["tasks"]["api"],
                         {"commits": 2, "branch": "pm/api"})
        task = self.json("GET", "/api/x/gitlinks/alpha/api")
        self.assertEqual(task, self.expected_code("alpha", "api"))
        self.assertEqual((task["state"], task["ahead"]), ("branch", 2))
        self.assertEqual([c["subject"] for c in task["commits"]],
                         ["Extend api", "Add api"])
        # As the library answers them, uncached too.
        gitlinks.clear_cache()
        self.assertEqual(self.json("GET", "/api/x/gitlinks/alpha/ui"),
                         self.expected_code("alpha", "ui"))
        self.json("GET", "/api/x/gitlinks/ghost", 404)
        self.json("GET", "/api/x/gitlinks/ghost/api", 404)
        self.json("GET", "/api/x/gitlinks/alpha/nope", 404)
        self.json("GET", "/api/x/gitlinks", 404)
        resp, _ = self.request("POST", "/api/x/gitlinks/alpha", body={})
        self.assertEqual(resp.status, 405)
        # The old core paths are gone.
        self.json("GET", "/api/code/alpha", 404)
        self.json("GET", "/api/burnup?project=alpha", 404)

    def test_modules_use_the_board_api(self):
        js = self.request("GET", "/x/burnup/burnup.js")[1].decode()
        self.assertTrue(js.startswith("// PM local board: "))
        for part in ("export function mount(b)", "board.sprintStrip(renderBurnup);",
                     "board.onEvents(onEvents);", '$("burnup").hidden = true;'):
            self.assertIn(part, js)
        code = self.request("GET", "/x/gitlinks/code.js")[1].decode()
        for part in ("export function mount(b)", "board.cardChip(codeChip);",
                     "board.onRender(syncCode);",
                     'board.detailSection({ title: "Code", render: renderCode });',
                     'className: "run-chip code merged", row: true',
                     "label: codeLabel(t)", "b.refresh();"):
            self.assertIn(part, code)
        for text in (js, code):
            self.assertNotIn("innerHTML", text)
            self.assertNotIn("feature(", text)
            self.assertNotIn('"/api/', text)  # board.api() only
        # The stylesheets kept their rules.
        css = self.request("GET", "/x/burnup/burnup.css")[1]
        self.assertIn(b".burnup .line.started { stroke: var(--focus); }", css)
        css = self.request("GET", "/x/gitlinks/code.css")[1]
        self.assertIn(b".run-chip.code.merged {", css)


class TestDisabling(BuiltinTestCase):
    def test_disable_through_state(self):
        for name, other in (("burnup", "gitlinks"), ("gitlinks", "burnup")):
            with self.subTest(plugin=name):
                self.assert_on(name)
                conn = db.connect()
                try:
                    state_mod.disable(conn, name)
                finally:
                    conn.close()
                self.assert_off(name)
                self.assert_on(other)
                self.assert_board_works()
                conn = db.connect()
                try:
                    state_mod.undisable(conn, name)
                finally:
                    conn.close()
                self.assert_on(name)
        self.assertEqual(self.json("GET", "/api/x/gitlinks/alpha"),
                         self.expected_code("alpha"))

    def test_disable_through_settings(self):
        out = self.json("PUT", "/api/plugins/burnup", body={"enabled": False})
        self.assertEqual(out["changed"], ["burnup"])
        self.assert_off("burnup")
        out = self.json("PUT", "/api/plugins/gitlinks",
                        body={"enabled": False})
        self.assertEqual(out["changed"], ["gitlinks"])
        self.assert_off("gitlinks")
        self.assert_board_works()
        # Turning them back on needs no trust step either.
        for name in ("burnup", "gitlinks"):
            row = self.rows()[name]
            self.assertEqual((row["can_enable"], row["enable_note"]),
                             (True, None))
            self.json("PUT", "/api/plugins/" + name, body={"enabled": True})
            self.assert_on(name)
        self.assertEqual(state_mod.read().enabled, {})
        self.assertEqual(
            self.json("GET", "/api/x/burnup?project=alpha&sprint=S1"),
            self.expected_burnup("S1"))

    def test_safe_mode(self):
        self.assert_on("burnup")  # mounted first, then safe mode
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            self.assertEqual(self.json("GET", "/api/plugins"),
                             {"plugins": [], "safe_mode": True})
            for path in ("/api/x/burnup?project=alpha&sprint=S1",
                         "/api/x/gitlinks/alpha", "/api/x/gitlinks/alpha/api",
                         "/x/burnup/burnup.js", "/x/burnup/burnup.css",
                         "/x/gitlinks/code.js", "/x/gitlinks/code.css"):
                self.assertEqual(self.status(path), 404, path)
            self.assert_board_works()


class TestCliCost(PluginTestCase):
    """Routes and board files are only served by the board server, so the
    default-enabled board built-ins don't make the CLI build a kernel."""

    def test_board_only_builtins_dont_wake_the_cli(self):
        with mock.patch.object(kernel_mod, "BUILTIN_DIR", REAL_BUILTIN_DIR):
            self.assertFalse(boot.wanted())
            self.assertIsNone(kernel_mod.peek())
        self.assertTrue(boot._builtin_default_enabled(REAL_BUILTIN_DIR))
        self.assertFalse(boot._builtin_default_enabled(REAL_BUILTIN_DIR,
                                                       "cli"))

    def test_a_builtin_with_a_command_still_does(self):
        make_plugin(self.builtin, "board-only", "def setup(api): pass\n",
                    default_enabled=True,
                    provides={"routes": [{"method": "GET", "path": ""}]})
        self.assertFalse(boot.wanted())
        make_plugin(self.builtin, "auto", "def setup(api): pass\n",
                    default_enabled=True, provides={"commands": ["auto"]})
        self.assertTrue(boot.wanted())

    def test_manifests_are_valid_and_default_enabled(self):
        for name in ("burnup", "gitlinks"):
            with self.subTest(plugin=name):
                m = manifest_mod.load(os.path.join(REAL_BUILTIN_DIR, name),
                                      "builtin")
                self.assertTrue(m.default_enabled)
                self.assertEqual(m.warnings, [])
                # Board-only: nothing a CLI process would use.
                self.assertEqual(sorted(k for k, v in m.provides.items() if v),
                                 ["css", "routes", "static"])

    def test_old_board_files_are_gone(self):
        from pmtool import server
        static = server.STATIC_DIR
        for rel in ("burnup.js", "code.js", "css/160-burnup.css",
                    "css/130-code.css"):
            self.assertFalse(os.path.exists(os.path.join(static, rel)), rel)
        routes_dir = os.path.join(os.path.dirname(static), "routes")
        for rel in ("burnup.py", "code.py"):
            self.assertFalse(os.path.exists(os.path.join(routes_dir, rel)),
                             rel)
