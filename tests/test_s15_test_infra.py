"""fix-s15-test-infra: the leftovers of QA's Sprint 15 theme pass that are
not the Chrome driver itself (that is tests/test_chrome_cleanup.py).

- Insights: sprint names that share a start ("History 1", "History 2")
  no longer cut to the same tick; ticks stay inside the chart and apart.
- The theme gallery: a card's credit and description are in the page's
  font, so a theme's bundled font arriving late doesn't reflow the grid.
- The Activity feed's kb rows become links also when the feed drew them
  before the knowledge base page was added (the cause of
  test_kb_board.test_feed_row_opens_the_entry failing).
- Test cleanup that kills a squad lead's process group tolerates the macOS
  EPERM for a group that only holds an unreaped zombie (the cause of
  test_squad_liveness.LeadEndsEarlyTest.test_cut_off_worker_resume_message
  failing in full runs).

The Chrome checks need PM_BROWSER_TESTS=1 (and Chrome)."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser

NODE = shutil.which("node")


def tick_source():
    js = board_files.read("insights-charts.js")
    start = js.index("export function sprintTick(")
    end = js.index("var TICK_CH")
    return js[start:end]


@unittest.skipUnless(NODE, "node is not installed")
class TestSprintTicks(unittest.TestCase):
    CASES = [
        ["Sprint 9", "Sprint 10"],
        ["History 1", "History 2", "History 3"],
        ["History 1", "History 2", "Foundation work"],
        ["Release candidate 1", "Release candidate 12", "Foundation work"],
        ["Alpha", "Beta release train"],
        ["Release-candidate-one", "Release-candidate-two"],
        ["History 1"],
    ]

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp)
        run = os.path.join(tmp, "run.mjs")
        with open(run, "w", encoding="utf-8") as f:
            f.write(tick_source() + "\nconsole.log(JSON.stringify(%s.map(sprintTicks)));\n"
                    % json.dumps(cls.CASES))
        res = subprocess.run([NODE, run], capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_ticks(self):
        self.assertEqual(self.out, [
            ["9", "10"],
            ["1", "2", "3"],                       # the shared word dropped
            ["Histo… 1", "Histo… 2", "Foundat…"],  # not shared by all: cut, end kept
            ["Relea… 1", "Rele… 12", "Foundat…"],
            ["Alpha", "Beta re…"],
            ["…ate-one", "…ate-two"],
            ["History…"],
        ])

    def test_ticks_of_one_axis_differ_and_are_short(self):
        for names, ticks in zip(self.CASES, self.out):
            self.assertEqual(len(set(ticks)), len(ticks), ticks)
            self.assertTrue(all(len(t) <= 8 for t in ticks), ticks)


class TestSources(unittest.TestCase):
    def test_kb_feed_rows_upgraded_when_the_page_is_added(self):
        js = board_files.read("kb-events.js")
        body = js.split("export function knowledgeKey(on) {", 1)[1].split("\n}\n", 1)[0]
        on = body.split("} else if", 1)[0]
        self.assertIn("upgrade();", on)

    def test_gallery_credit_in_the_page_font(self):
        css = board_files.read("css/710-theme-gallery.css")
        rule = re.search(r"\.tg-credit, \.tg-desc \{([^}]*)\}", css).group(1)
        self.assertIn("font-family: var(--font-body)", rule)


class TestKillAllTakesAZombieGroup(unittest.TestCase):
    """SquadRuntimeCase._kill_all on a lead whose wrapper has exited but
    was not reaped: macOS killpg says EPERM; the cleanup reaps it and
    passes (it raised PermissionError before)."""

    def test_unreaped_wrapper(self):
        from pmtool import squad_runtime
        from tests.test_squad_runtime import SquadRuntimeCase
        p = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        end = time.monotonic() + 30
        while time.monotonic() < end:   # exited, still a zombie (not waited)
            st = subprocess.run(["ps", "-o", "stat=", "-p", str(p.pid)], capture_output=True,
                                text=True).stdout.strip()
            if not st or st.startswith("Z"):
                break
            time.sleep(0.02)
        squad_runtime._CHILDREN[p.pid] = p
        self.addCleanup(squad_runtime._CHILDREN.pop, p.pid, None)
        case = SquadRuntimeCase("run")
        case.pids = [p.pid]
        case._kill_all()
        self.assertIsNotNone(p.returncode)


# ---------------------------------------------------------------- Chrome

def history_names(conn):
    from pmtool import db
    import importlib.util
    from tests.test_board_leftovers_3 import load_shots
    load_shots().seed_history(conn, sprints=12)
    for i, (old,) in enumerate(conn.execute(
            "SELECT name FROM sprints WHERE name LIKE 'History %' ORDER BY id").fetchall()):
        new = "Release candidate %d" % (i + 1)
        with conn:
            conn.execute("UPDATE sprints SET name = ? WHERE name = ?", (new, old))
            conn.execute("UPDATE tasks SET sprint = ? WHERE sprint = ?", (new, old))
    assert db  # (imported for the connection's module)


AXIS = """JSON.stringify([...document.querySelectorAll('.ins-svg')].map(s => {
  var box = s.parentElement.getBoundingClientRect();
  var t = [...s.querySelectorAll('.axis text:not(.n)')].filter(n => +n.getAttribute('y') > 175);
  var r = t.map(n => n.getBoundingClientRect());
  return {labels: t.map(n => n.textContent),
          out: t.filter((n, i) => r[i].left < box.left - 0.5 || r[i].right > box.right + 0.5).map(n => n.textContent),
          overlap: r.some((b, i) => i && b.left < r[i - 1].right)};
}))"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestInsightsAxisInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10, prepare=history_names)

    def test_ticks_apart_and_inside(self):
        b = self.b
        for w in (390, 641, 1024, 1440):
            b.size(w, 1200)
            b.open("/insights?project=demo")
            b.wait("document.querySelectorAll('.ins-svg').length >= 3", 15)
            charts = [c for c in json.loads(b.js(AXIS)) if c["labels"]]   # the sprint charts
            self.assertGreaterEqual(len(charts), 3, w)
            for c in charts:
                self.assertEqual(len(set(c["labels"])), len(c["labels"]), (w, c))
                self.assertEqual(c["out"], [], (w, c))
                self.assertFalse(c["overlap"], (w, c))
            b.shot("insights-axis-%d" % w)


CARDS = """JSON.stringify([...document.querySelectorAll('.tg-card')].map(c => {
  var r = c.getBoundingClientRect(); return [c.querySelector('.tg-name').textContent, Math.round(r.top + scrollY), Math.round(r.height)]; }))"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGalleryFontSwapInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=5)
        cls.b.cdp.call("Network.enable")
        cls.b.cdp.call("Network.setCacheDisabled", cacheDisabled=True)

    def cards(self, w, blocked):
        b = self.b
        b.cdp.call("Network.setBlockedURLs", urls=["*.woff2"] if blocked else [])
        b.size(w, 900)
        b.open("/settings/board?project=demo")
        b.wait("document.querySelectorAll('.tg-card').length >= 22", 15)
        b.js("document.fonts.ready.then(() => 1)")
        return json.loads(b.js(CARDS))

    def test_cards_keep_their_place_when_fonts_arrive(self):
        for w in (390, 1024, 1440):
            without = self.cards(w, True)
            withf = self.cards(w, False)
            self.assertEqual(without, withf, w)
        self.b.cdp.call("Network.setBlockedURLs", urls=[])


if __name__ == "__main__":
    unittest.main()
