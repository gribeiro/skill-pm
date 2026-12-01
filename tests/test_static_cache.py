"""The board's static files go out with validators (pmtool/static_cache.py):
an ETag and Cache-Control: no-cache, 304 for a current copy; the page and
the API stay no-store. A changed file is sent at once. The Chrome checks
(PM_BROWSER_TESTS=1) show a reload moves no file bodies and a Back after a
change never runs old modules."""
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import server, static_cache
from tests.test_lan import LanCase
from tests.test_plugin_board import DEMO_JS, BoardPluginTestCase
from tests.test_server import ServerTestCase

BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
MARK_RE = re.compile(rb'<meta name="pm-static" content="([0-9a-f]+)">')


class TestStaticEtagRules(unittest.TestCase):
    def test_etag_is_strong_and_follows_the_bytes(self):
        a, b = static_cache.etag(b"one"), static_cache.etag(b"two")
        self.assertRegex(a, r'^"[0-9a-f]{32}"$')
        self.assertNotEqual(a, b)
        self.assertEqual(a, static_cache.etag(b"one"))

    def test_if_none_match(self):
        tag = static_cache.etag(b"x")
        for value, hit in ((tag, True), ("W/" + tag, True), ("*", True),
                           ('"other", ' + tag, True), ('"other"', False),
                           ("", False), (None, False), (tag[1:-1], False)):
            with self.subTest(value=value):
                self.assertIs(static_cache.matches(value, tag), hit)


class TestStaticFilesServed(ServerTestCase):
    def check_file(self, path):
        resp, body = self.request("GET", path)
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Cache-Control"), "no-cache")
        tag = resp.getheader("ETag")
        self.assertEqual(tag, static_cache.etag(body))
        self.assertIn("default-src 'self'",
                      resp.getheader("Content-Security-Policy"))
        self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")
        for method in ("GET", "HEAD"):
            resp, data = self.request(method, path,
                                      headers={"If-None-Match": tag})
            self.assertEqual((resp.status, data), (304, b""), method)
            self.assertEqual(resp.getheader("ETag"), tag)
            self.assertEqual(resp.getheader("Cache-Control"), "no-cache")
            # The length the 200 has (RFC 9110 8.6), never 0.
            self.assertEqual(resp.getheader("Content-Length"), str(len(body)))
        resp, data = self.request("GET", path,
                                  headers={"If-None-Match": '"stale"'})
        self.assertEqual((resp.status, data), (200, body))
        resp, data = self.request("HEAD", path)
        self.assertEqual((resp.status, data), (200, b""))
        self.assertEqual(resp.getheader("ETag"), tag)
        return body

    def test_files_modules_js_css_and_fonts(self):
        for path in ("/state.js", "/stale.js", "/theme.js", "/app.css",
                     "/modules.js", "/favicon.svg"):
            with self.subTest(path=path):
                self.check_file(path)
        _, html = self.request("GET", "/")
        for href in re.findall(rb'<link rel="stylesheet" href="([^"]+)">',
                               html)[:3]:
            self.check_file(href.decode())

    def test_keep_alive_after_a_304(self):
        # No body after a 304: the next answer on the connection is whole.
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/state.js", headers={"Host": self.host})
        first = conn.getresponse()
        body = first.read()
        conn.request("GET", "/state.js", headers={
            "Host": self.host, "If-None-Match": first.getheader("ETag")})
        r = conn.getresponse()
        self.assertEqual((r.status, r.read()), (304, b""))
        conn.request("GET", "/state.js", headers={"Host": self.host})
        r = conn.getresponse()
        self.assertEqual((r.status, r.read()), (200, body))

    def test_page_routes_stay_no_store_and_carry_the_mark(self):
        for path in ("/", "/index.html", "/squads", "/settings"):
            with self.subTest(path=path):
                resp, html = self.request("GET", path)
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.getheader("Cache-Control"), "no-store")
                self.assertIsNone(resp.getheader("ETag"))
                self.assertEqual(html.count(b'name="pm-write-token"'), 1)
                self.assertEqual(len(MARK_RE.findall(html)), 1)
                # The mark comes before theme.js, which reads it.
                self.assertLess(html.index(b'name="pm-static"'),
                                html.index(b"/theme.js"))
                resp, _ = self.request("GET", path,
                                       headers={"If-None-Match": "*"})
                self.assertEqual(resp.status, 200)

    def test_mark_is_stable_and_cheap(self):
        _, a = self.request("GET", "/")
        _, b = self.request("GET", "/")
        self.assertEqual(MARK_RE.search(a).group(1), MARK_RE.search(b).group(1))
        t = time.perf_counter()
        static_cache.mark(server.STATIC_DIR)
        self.assertLess(time.perf_counter() - t, 2.0)

    def test_api_and_errors_stay_no_store(self):
        for path, status in (("/api/projects", 200), ("/nope.js", 404),
                             ("/../server.py", 404)):
            with self.subTest(path=path):
                resp, _ = self.request("GET", path,
                                       headers={"If-None-Match": "*"})
                self.assertEqual(resp.status, status)
                self.assertEqual(resp.getheader("Cache-Control"), "no-store")
                self.assertIsNone(resp.getheader("ETag"))


class TestChangedFile(ServerTestCase):
    """A file changed under a running server: the next request gets it."""

    def setUp(self):
        super().setUp()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.static = os.path.join(d, "static")
        shutil.copytree(server.STATIC_DIR, self.static)
        p = mock.patch.object(server, "STATIC_DIR", self.static)
        p.start()
        self.addCleanup(p.stop)

    def test_next_request_gets_the_new_content(self):
        resp, old = self.request("GET", "/state.js")
        tag = resp.getheader("ETag")
        _, page = self.request("GET", "/")
        mark = MARK_RE.search(page).group(1)
        with open(os.path.join(self.static, "state.js"), "ab") as f:
            f.write(b"\n// changed under a running server\n")
        resp, new = self.request("GET", "/state.js",
                                 headers={"If-None-Match": tag})
        self.assertEqual(resp.status, 200)
        self.assertEqual(new, old + b"\n// changed under a running server\n")
        self.assertNotEqual(resp.getheader("ETag"), tag)
        self.assertEqual(resp.getheader("ETag"), static_cache.etag(new))
        _, page = self.request("GET", "/")
        self.assertNotEqual(MARK_RE.search(page).group(1), mark)
        # Unchanged files still answer 304 to their old tag.
        resp, _ = self.request("GET", "/app.js")
        resp2, data = self.request("GET", "/app.js", headers={
            "If-None-Match": resp.getheader("ETag")})
        self.assertEqual((resp2.status, data), (304, b""))

    def test_a_new_or_removed_file_changes_the_mark(self):
        first = static_cache.mark(self.static)
        new = os.path.join(self.static, "css", "999-zz-test.css")
        with open(new, "w") as f:
            f.write("a{}")
        second = static_cache.mark(self.static)
        os.remove(new)
        self.assertNotEqual(first, second)
        # The same files as before: the same mark.
        self.assertEqual(static_cache.mark(self.static), first)


class TestPluginFiles(BoardPluginTestCase):
    def test_validators_and_a_changed_file(self):
        root = self.demo()
        resp, body = self.request("GET", "/x/demo/demo.js?v=1.0.0")
        self.assertEqual((resp.status, body.decode()), (200, DEMO_JS))
        tag = resp.getheader("ETag")
        self.assertEqual(resp.getheader("Cache-Control"), "no-cache")
        resp, data = self.request("GET", "/x/demo/demo.js?v=1.0.0",
                                  headers={"If-None-Match": tag})
        self.assertEqual((resp.status, data), (304, b""))
        with open(os.path.join(root, "static", "demo.js"), "a") as f:
            f.write("// v2\n")
        resp, data = self.request("GET", "/x/demo/demo.js?v=1.0.0",
                                  headers={"If-None-Match": tag})
        self.assertEqual((resp.status, data.decode()), (200, DEMO_JS + "// v2\n"))
        # Undeclared files are still refused, whatever the validator.
        resp, _ = self.request("GET", "/x/demo/secret.js",
                               headers={"If-None-Match": "*"})
        self.assertEqual(resp.status, 404)


class TestLanGateFirst(LanCase):
    def test_no_file_or_304_before_login(self):
        resp, data = self.request("GET", "/state.js",
                                  headers={"If-None-Match": "*"})
        self.assertEqual(resp.status, 401)
        self.assertIsNone(resp.getheader("ETag"))
        self.assert_nothing_leaks(data)
        cookie = self.cookie()
        resp, body = self.request("GET", "/state.js", cookie=cookie)
        self.assertEqual(resp.status, 200)
        resp, data = self.request("GET", "/state.js", cookie=cookie, headers={
            "If-None-Match": resp.getheader("ETag")})
        self.assertEqual((resp.status, data), (304, b""))


# ---------------------------------------------------------------- Chrome

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestReloadInChrome(unittest.TestCase):
    """A real board in headless Chrome, served from a copy of static/."""

    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_3 import load_shots
        cls.shots = shots = load_shots()
        if not shots.find_chrome():
            raise unittest.SkipTest("Chrome not found")
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.static = os.path.join(cls.tmp, "static")
        shutil.copytree(server.STATIC_DIR, cls.static)
        p = mock.patch.object(server, "STATIC_DIR", cls.static)
        p.start()
        cls.addClassCleanup(p.stop)
        cls.log, cls.lock = [], threading.Lock()
        orig = server.BoardHandler._send

        def _send(handler, status, body, *a, **kw):
            with cls.lock:
                cls.log.append((handler.path, status,
                                0 if status == 304 else len(body)))
            return orig(handler, status, body, *a, **kw)
        p = mock.patch.object(server.BoardHandler, "_send", _send)
        p.start()
        cls.addClassCleanup(p.stop)
        path = shots.prepare_db(cls.tmp, None, 30)
        srv = server.BoardServer("127.0.0.1", 0, db_path=path)
        srv.quiet = True
        threading.Thread(target=srv.serve_forever, args=(0.05,),
                         daemon=True).start()
        cls.addClassCleanup(srv.server_close)
        cls.addClassCleanup(srv.shutdown)
        cls.base = srv.url.rstrip("/")
        chrome = shots.Chrome(shots.find_chrome())
        cls.addClassCleanup(chrome.close)
        chrome.wait_port()
        ws = shots.WebSocket(chrome.page_ws_url())
        cls.addClassCleanup(ws.close)
        cls.cdp = shots.CDP(ws)
        cls.cdp.call("Page.enable")
        cls.cdp.call("Emulation.setDeviceMetricsOverride", width=1280,
                     height=800, deviceScaleFactor=1, mobile=False)

    def static_rows(self):
        with self.lock:
            return [r for r in self.log if not r[0].startswith("/api/")]

    def settle(self, timeout=60):
        self.shots.wait_rendered(self.cdp, timeout=timeout)
        # Lazy files (plugin modules, fonts) after the first render.
        n, end = -1, time.monotonic() + 15
        while time.monotonic() < end:
            time.sleep(1)
            m = len(self.static_rows())
            if m == n:
                return
            n = m

    def go(self, method, **params):
        with self.lock:
            self.log.clear()
        self.cdp.call(method, **params)
        time.sleep(0.5)
        self.settle()
        return self.static_rows()

    def nav_type(self):
        return self.cdp.evaluate(
            "performance.getEntriesByType('navigation')[0].type")

    def test_1_reload_moves_no_static_bodies(self):
        first = self.go("Page.navigate", url=self.base + "/?project=demo")
        self.assertGreater(len(first), 100)
        self.assertTrue(all(s == 200 for _, s, _ in first), first[:5])
        again = self.go("Page.reload")
        self.assertEqual(self.nav_type(), "reload")
        pages = [r for r in again if r[0].split("?")[0] == "/"]
        files = [r for r in again if r[0].split("?")[0] != "/"]
        self.assertEqual(len(pages), 1, again[:5])
        self.assertGreaterEqual(len(files), len(first) - 1)
        self.assertEqual([r for r in files if r[1] != 304], [])
        self.assertEqual(sum(n for _, _, n in files), 0)

    def back(self):
        self.cdp.call("Page.navigate", url=self.base + "/api/info")
        time.sleep(1)
        h = self.cdp.call("Page.getNavigationHistory")
        return self.go("Page.navigateToHistoryEntry",
                       entryId=h["entries"][h["currentIndex"] - 1]["id"])

    def test_2_back_after_a_change_runs_only_new_code(self):
        self.go("Page.navigate", url=self.base + "/?project=demo")
        # Back with nothing changed: the page as it was, no reload.
        self.back()
        self.assertEqual(self.nav_type(), "back_forward")
        # Every module and stylesheet changes; then Back.
        js = [n for n in os.listdir(self.static) if n.endswith(".js")]
        for n in js:
            with open(os.path.join(self.static, n), "a") as f:
                f.write("\n;globalThis.__pmNew = (globalThis.__pmNew || 0) + 1;\n")
        css = [n for n in os.listdir(os.path.join(self.static, "css"))
               if n.endswith(".css")]
        for n in css:
            with open(os.path.join(self.static, "css", n), "a") as f:
                f.write("\n.pm-test-new { color: inherit; }\n")
        rows = self.back()
        # Every module ran its new text (none of them the old one) ...
        self.assertEqual(self.cdp.evaluate("globalThis.__pmNew || 0"), len(js))
        self.assertEqual(self.cdp.evaluate(
            "[...document.styleSheets].filter(s => [...s.cssRules].some("
            "r => r.selectorText === '.pm-test-new')).length"),
            len(css))
        # ... because theme.js stopped the Back load and reloaded.
        self.assertEqual(self.nav_type(), "reload")
        got = {r[0].split("?")[0] for r in rows if r[1] == 200}
        self.assertIn("/state.js", got)
        self.assertEqual(self.cdp.evaluate(
            "document.querySelectorAll('#board .card').length > 0"), True)


if __name__ == "__main__":
    unittest.main()
