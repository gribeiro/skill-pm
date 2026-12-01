"""tests/width_bands.py: the widths at which the board's JavaScript reads
the viewport, so a width sweep loads the page again there and only
resizes it in between. No Chrome is started."""
import shutil
import tempfile
import unittest
from pathlib import Path

from tests import width_bands as wb


class BoundariesTest(unittest.TestCase):
    def test_the_boards_javascript_breakpoints_are_found(self):
        found = wb.boundaries()
        for q in (("max", 640.0), ("max", 767.0), ("max", 1023.0), ("min", 1024.0)):
            self.assertIn(q, found)

    def test_a_new_query_adds_a_band(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        Path(d, "a.js").write_text('var P = "(max-width: 640px)";\n')
        Path(d, "b.css").write_text("@media (max-width: 900px) {}\n")   # CSS is not JavaScript
        qs = tuple(wb.boundaries(d))
        self.assertEqual(qs, (("max", 640.0),))
        self.assertEqual(wb.steps((390, 640, 641, 900, 1000), qs),
                         [(390, True), (640, False), (641, True), (900, False), (1000, False)])
        Path(d, "c.js").write_text("matchMedia('(min-width: 60em)')\n")
        qs = tuple(wb.boundaries(d))
        self.assertEqual(qs, (("max", 640.0), ("min", 960.0)))
        self.assertEqual([f for _, f in wb.steps((641, 959, 960, 1440), qs)],
                         [True, False, True, False])

    def test_steps_reload_at_every_band_change_in_order(self):
        qs = (("max", 640.0), ("min", 1024.0))
        # Going back into a band is a fresh load too.
        self.assertEqual([f for _, f in wb.steps((1440, 390, 1024, 700), qs)], [True, True, True, True])
        self.assertEqual(wb.steps((), qs), [])

    def test_the_tablet_sweep(self):
        widths = (641, 660, 700, 740, 767, 768, 800, 820, 860, 900, 960, 1000, 1023)
        self.assertEqual([w for w, f in wb.steps(widths) if f], [641, 768, 900])


if __name__ == "__main__":
    unittest.main()
