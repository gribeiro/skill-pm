"""The board's static files: the page script is split into ES modules."""
import os
import re
import unittest

from pmtool import server
from tests.test_server import ServerTestCase

MODULES = ("app.js", "core.js", "board.js", "detail.js", "squads.js")
# Classic scripts loaded with their own tag, outside the module graph.
SCRIPTS = ("stale.js",)
MAX_LINES = 400
IMPORT_RE = re.compile(rb'^import\b[^;]*?\bfrom\s+"([^"]+)";', re.M | re.S)


class TestBoardModules(ServerTestCase):
    def test_each_module_is_served_as_javascript(self):
        for name in MODULES:
            for method in ("GET", "HEAD"):
                with self.subTest(module=name, method=method):
                    resp, data = self.request(method, "/" + name)
                    self.assertEqual(resp.status, 200)
                    ctype = resp.getheader("Content-Type")
                    # Module scripts are refused without a JavaScript type.
                    self.assertRegex(ctype, r"^(text|application)/javascript"
                                            r"; charset=utf-8$")
                    self.assertEqual(resp.getheader("X-Content-Type-Options"),
                                     "nosniff")
                    if method == "GET":
                        self.assertTrue(data)
                        self.assertNotIn(b"innerHTML", data)

    def test_index_references_every_module(self):
        _, html = self.request("GET", "/")
        self.assertIn(b'<script type="module" src="/app.js"></script>', html)
        for name in MODULES[1:]:
            self.assertIn(('<link rel="modulepreload" href="/%s">' % name)
                          .encode(), html)
        # Every script in static/ is referenced, with an absolute path so the
        # page also works under /squad/<name>.
        on_disk = sorted(f for f in os.listdir(server.STATIC_DIR)
                         if f.endswith(".js"))
        self.assertEqual(on_disk, sorted(MODULES + SCRIPTS))
        refs = re.findall(rb'(?:src|href)="([^"]+\.js)"', html)
        self.assertEqual(sorted(r.decode() for r in refs),
                         sorted("/" + m for m in MODULES + SCRIPTS))

    def test_imports_resolve_to_served_modules(self):
        seen = set()
        for name in MODULES:
            _, js = self.request("GET", "/" + name)
            for target in IMPORT_RE.findall(js):
                with self.subTest(module=name, imports=target):
                    self.assertTrue(target.startswith(b"/"), target)
                    resp, _ = self.request("GET", target.decode())
                    self.assertEqual(resp.status, 200)
                    seen.add(target.decode().lstrip("/"))
        # app.js imports every other module, and nothing imports app.js.
        self.assertEqual(seen, set(MODULES[1:]))

    def test_modules_stay_small(self):
        for name in MODULES + SCRIPTS:
            with open(os.path.join(server.STATIC_DIR, name),
                      encoding="utf-8") as f:
                lines = f.read().count("\n")
            with self.subTest(module=name, lines=lines):
                self.assertLessEqual(lines, MAX_LINES)


if __name__ == "__main__":
    unittest.main()
