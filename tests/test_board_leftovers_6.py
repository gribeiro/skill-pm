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
