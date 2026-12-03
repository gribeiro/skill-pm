"""The API route table (pmtool/routes/): discovery, dispatch of any method
and the generated docstring table."""
import os
import re

from pmtool import routes, server
from tests.test_server import ServerTestCase


class TestTable(ServerTestCase):
    def test_every_module_in_the_package_registers(self):
        mods = {r.module.rsplit(".", 1)[1] for r in routes.table()}
        on_disk = {n[:-3] for n in os.listdir(os.path.dirname(routes.__file__))
                   if n.endswith(".py") and not n.startswith("_")}
        self.assertEqual(mods, on_disk)
        keys = [(r.method, r.segments) for r in routes.table()]
        self.assertEqual(len(keys), len(set(keys)))

    def test_docstring_lists_every_route(self):
        # Generated from the registrations, so it can't miss one. (The
        # README's table is prose for people and isn't forced to list every
        # route: a required row there would be a shared list again.)
        for r in routes.table():
            with self.subTest(route=r):
                self.assertRegex(server.__doc__, r"(?m)^    %s +/api/%s(?![\w/])"
                                 % (r.method, re.escape(r.path)))

    def test_a_new_route_module_needs_no_server_change(self):
        # What a feature's routes/<feature>.py does, minus the file.
        seen = []

        def handler(req):
            seen.append((req.params, req.body))
            return 202, {"deleted": req.params["x"]}, {"X-Test": "1"}

        r = routes.Route("DELETE", "zz-test/<x>", "", "test only", handler, body=True)
        routes.table().append(r)
        self.addCleanup(routes.table().remove, r)
        resp, data = self.request("DELETE", "/api/zz-test/a%20b", body={"k": 1})
        self.assertEqual(resp.status, 202, data)
        self.assertEqual(resp.getheader("X-Test"), "1")
        self.assertEqual(seen, [({"x": "a b"}, {"k": 1})])
        # Writes go through the same guards: JSON body and Origin.
        self.error("DELETE", "/api/zz-test/a", 415, body="x",
                   headers={"Content-Type": "text/plain"})
        self.error("DELETE", "/api/zz-test/a", 403, body={},
                   headers={"Origin": "http://evil.example"})
        resp, _ = self.request("GET", "/api/zz-test/a")
        self.assertEqual(resp.status, 405)
        self.assertEqual(resp.getheader("Allow"), "DELETE")
        # An unsupported method on an unknown path advertises all methods.
        resp, _ = self.request("OPTIONS", "/api/nothing")
        self.assertEqual(resp.status, 405)
        self.assertEqual(resp.getheader("Allow"),
                         "GET, HEAD, DELETE, PATCH, POST, PUT")
