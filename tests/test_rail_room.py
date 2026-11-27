"""The Activity rail's room beside a short board (``static/rail-room.js``)
without a ResizeObserver loop (resizeobserver-loop-warning).

rail-room.js observes main's .wrap and the boxes above the board row, and
sets --rail-room, which resizes the rail and so the observed .wrap. Done
inside the observer's callback, that logged "ResizeObserver loop completed
with undelivered notifications" when the board above the row changed (a
saved view, a filter, the sprint strip folding) on a board that fits the
window. The callback now only asks for a measure in the next frame.

The Chrome check runs with PM_BROWSER_TESTS=1 (it starts Chrome) on the
harness of tests/qa/test_board_scroll_bottom.py."""
import os
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = ROOT / "pmtool/static/rail-room.js"


class TestRailRoomStatic(unittest.TestCase):
    def test_observer_defers_the_measure_to_a_frame(self):
        js = JS.read_text(encoding="utf-8")
        self.assertIn("new ResizeObserver(later)", js)
        self.assertNotIn("new ResizeObserver(measure)", js)
        later = re.search(r"function later\(\) \{(.*?)\n\}", js, re.S)
        self.assertIsNotNone(later)
        self.assertIn("requestAnimationFrame(", later.group(1))
        # One frame per burst of notifications.
        self.assertIn("if (frame) return;", later.group(1))

    def test_writes_only_a_changed_value(self):
        js = JS.read_text(encoding="utf-8")
        self.assertIn("if (room === last) return;", js)


if os.environ.get("PM_BROWSER_TESTS") == "1":
    import time

    from tests.qa import test_board_scroll_bottom as _qa

    setUpModule = _qa.setUpModule
    tearDownModule = _qa.tearDownModule

    LISTEN = ("window.__roLoop = []; addEventListener('error', e => {"
              " if (/ResizeObserver/.test(e.message)) window.__roLoop.push(e.message); });")

    class TestNoResizeObserverLoopInChrome(unittest.TestCase):
        def test_changing_the_board_above_the_rail_logs_no_loop(self):
            cdp = _qa.H["cdp"]
            cdp.call("Page.addScriptToEvaluateOnNewDocument", source=LISTEN)
            for vp in (("1440", 1440, 900, False), ("1300", 1300, 800, False)):
                for project in (_qa.FEW, _qa.LONG):
                    with self.subTest(width=vp[0], project=project):
                        _qa.open_page("/", project, vp)
                        self.assertTrue(cdp.evaluate("Array.isArray(window.__roLoop)"))
                        room = cdp.evaluate("getComputedStyle(document.querySelector('main .board-layout'))"
                                            ".getPropertyValue('--rail-room')")
                        self.assertRegex(room.strip(), r"^\d+px$")
                        for act in (
                            "document.getElementById('sprint-toggle').click()",
                            "document.getElementById('burnup-toggle').click()",
                            "history.pushState(null, '', '/?label=perf&project=%s');"
                            " dispatchEvent(new PopStateEvent('popstate'))" % project,
                            "history.pushState(null, '', '/?project=%s');"
                            " dispatchEvent(new PopStateEvent('popstate'))" % project,
                            "import('/display.js').then(m => m.setDisplay({group: 'priority'}))",
                            "import('/display.js').then(m => m.setDisplay(null))",
                        ):
                            cdp.evaluate("(() => { %s; })()" % act)
                            time.sleep(0.4)
                        self.assertEqual(cdp.evaluate("window.__roLoop"), [])
                        # The room still follows the row's top.
                        m = cdp.evaluate(
                            "(() => { const l = document.querySelector('main .board-layout');"
                            " const pad = parseFloat(getComputedStyle(l.parentElement).paddingBottom);"
                            " return [parseFloat(getComputedStyle(l).getPropertyValue('--rail-room')),"
                            " Math.max(0, Math.floor(document.documentElement.clientHeight"
                            " - (l.getBoundingClientRect().top + scrollY) - pad))]; })()")
                        self.assertEqual(m[0], m[1])


if __name__ == "__main__":
    unittest.main()
