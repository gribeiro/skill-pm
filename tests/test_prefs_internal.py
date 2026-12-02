"""pm's internal prefs (``launch.*``, the launch claims) are not board
preferences: ``GET /api/prefs`` leaves them out while a launch runs (so the
Settings page never shows them), ``PUT /api/prefs`` refuses them, and the
user still reads them with ``pm prefs list --all`` (pmtool/prefs.py)."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from pmtool import cli, db, launch_claim, plugin_trust, prefs
from tests.test_server import ServerTestCase


class InternalPrefs(ServerTestCase):
    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "alpha"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_hidden_while_a_launch_runs(self):
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        prefs.set_pref(conn, "project", "board.display", {"x": 1}, "alpha")
        with launch_claim.held(conn, "alpha", "squad", "web"):
            k = launch_claim.key("squad", "web")
            self.assertIn(k, prefs.list_prefs(conn, "project", "alpha"))
            view = self.get("/api/prefs?project=alpha")
            for layer in ("overrides", "prefs"):
                self.assertNotIn(k, view[layer])
                self.assertIn("board.display", view[layer])
            # The user still sees it, with --all (and by name).
            rc, out, _ = self.pm("prefs", "list")
            self.assertEqual(rc, 0)
            self.assertNotIn(k, out)
            self.assertIn("board.display", out)
            rc, out, _ = self.pm("prefs", "list", "--all")
            self.assertIn(k, out)
            rc, out, _ = self.pm("prefs", "get", "--all", "--json")
            self.assertIn(k, json.loads(out)["prefs"])
            rc, out, _ = self.pm("prefs", "get")
            self.assertNotIn(k, out)
            rc, out, _ = self.pm("prefs", "get", k)
            self.assertIn("(project)", out)
        self.assertNotIn(k, prefs.list_prefs(conn, "project", "alpha"))

    def test_put_refuses_and_its_answer_hides_them(self):
        resp, data = self.request("PUT", "/api/prefs", {
            "scope": "project", "project": "alpha",
            "key": "launch.squad.web", "value": {}})
        self.assertEqual(resp.status, 403, data)
        # Never `pm prefs unset`: pm recover names a stuck holder
        # (tests/test_launch_claim_unset.py).
        err = json.loads(data)["error"]
        self.assertIn("`pm recover`", err)
        self.assertNotIn("pm prefs unset", err)
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        with launch_claim.held(conn, "alpha", "worker", "api"):
            resp, data = self.request("PUT", "/api/prefs", {
                "scope": "project", "project": "alpha",
                "key": "board.collapsed", "value": ["P1"]})
            self.assertEqual(resp.status, 200, data)
            self.assertFalse([k for k in json.loads(data)["prefs"]
                              if k.startswith("launch.")])


if __name__ == "__main__":
    unittest.main()
