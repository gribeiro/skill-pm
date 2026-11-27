"""Board leftovers from Sprint 12 (board-leftovers-6), one class per item;
see changes/board-leftovers-6.md. Static and node checks always run; the
Chrome checks need PM_BROWSER_TESTS=1 (and Chrome), and every one sets its
window size first."""
import json
import os
import unittest

from tests import board_files
from tests.test_board_leftovers_5 import NODE, run_node

read = board_files.read


# --------------------------------------------- durShort: days from 48 hours

@unittest.skipUnless(NODE, "node is not installed")
class TestDurShortDays(unittest.TestCase):
    """Insights' coarse durations (axis ticks, findings, tables) said
    "216h" for nine days; from 48 hours on they are days."""

    def test_values(self):
        run = ('import { durShort } from "./g.mjs";\n'
               "const h = 3600;\n"
               "console.log(JSON.stringify([durShort(2460), durShort(7500), durShort(47 * h + 1800),"
               " durShort(48 * h), durShort(216 * h), durShort(60 * h + 900), durShort(30 * 24 * h)]));\n")
        out = run_node({"g.mjs": read("insights-geom.js"), "run.mjs": run}, "run.mjs")
        self.assertEqual(out, ["41m", "2h 5m", "47h 30m", "2d", "9d", "2d 12h", "30d"])


# ------------------------------------ pm serve --status: the short check only

from tests.test_serve_ensure import EnsureTestCase  # noqa: E402


class TestStatusShortCheckOnly(EnsureTestCase):
    """`pm serve --status` on a recorded server that doesn't answer took up
    to BUSY_PROBE_TIMEOUT (10 s) more: it ran --ensure's second, longer
    check. It now makes the short check only and says the server isn't
    answering; --ensure keeps the long check."""

    def test_hung_server(self):
        import time
        from unittest import mock
        from pmtool import server
        first = self.ensure()
        calls = []

        def hung(host, port, timeout=None):
            calls.append(timeout)
            return False
        t0 = time.monotonic()
        with mock.patch.object(server, "_healthy", hung):
            st = self.j("serve", "--status")
        self.assertLess(time.monotonic() - t0, 8)
        self.assertEqual(calls, [None])
        self.assertEqual((st["running"], st["answering"], st["pid"], st["url"]),
                         (True, False, first["pid"], first["url"]))
        self.assertTrue(os.path.exists(self.state_file))  # kept for --ensure
        # --ensure still gives it the long check before giving up on it.
        calls.clear()
        with mock.patch.object(server, "_healthy", hung):
            server.running_server()
        self.assertEqual(calls, [None, server.BUSY_PROBE_TIMEOUT])

    def test_answering_and_gone(self):
        first = self.ensure()
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["answering"], st["pid"]), (True, True, first["pid"]))
        self.j("serve", "--stop")
        st = self.j("serve", "--status")
        self.assertEqual((st["running"], st["answering"]), (False, False))

    def test_text(self):
        from unittest import mock
        from pmtool import server
        self.ensure()
        with mock.patch.object(server, "_healthy", lambda *a, **k: False):
            data, text = server.cmd_serve(mock.Mock(json=False), mock.Mock(
                ensure=False, stop=False, status=True))
        self.assertIn("is not answering (busy or hung)", text)
