"""Chrome regression for hiding run badges without hiding launch routes."""

import json
import os
import tempfile
import unittest
from unittest import mock

from pmtool import db, model_registry, runs
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_route_launch import fake_bin


def prepare(conn):
    model_registry.add(conn, "gpt-6.2-sol", provider="openai", runner="codex",
                       model_id="gpt-6.2-sol")
    model_registry.add(conn, "opus-cli", provider="anthropic", runner="claude", model_id="opus")
    for slug, title, model in (
        ("default-route", "Use the project default", None),
        ("cannot-start", "Check the unavailable worker", "opus-cli"),
        ("explicit-route", "Check the Codex route", "gpt-6.2-sol"),
    ):
        db.add_task(conn, "demo", slug, title, priority="P0", sprint="Board polish", model=model)
    # This task has both a route and an actual failed run in the same row.
    runs.start_run(conn, "demo", "cannot-start", model="opus-cli")
    runs.finish_run(conn, "demo", "cannot-start", "ok")
    runs.start_run(conn, "demo", "cannot-start", model="opus-cli")
    runs.finish_run(conn, "demo", "cannot-start", "failed")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class DisplayHideRunsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        bins = fake_bin(os.path.join(tmp.name, "bin"), "codex")
        env = mock.patch.dict(os.environ, {
            "PATH": os.pathsep.join([bins, "/usr/bin", "/bin"]),
            "PM_CODEX_BIN": os.path.join(bins, "codex"),
            "PM_CLAUDE_BIN": "/nonexistent/claude",
        })
        env.start()
        cls.addClassCleanup(env.stop)
        cls.b = Browser(cls, n_tasks=5, prepare=prepare)

    def card(self, slug):
        return self.b.js("""(() => {
            const card = document.querySelector(%s);
            const route = card.querySelector('.route-chip');
            const visible = node => node && node.checkVisibility({visibilityProperty: true});
            return {
                height: card.getBoundingClientRect().height,
                route: route?.querySelector('.route-model').textContent || null,
                routeVisible: !!visible(route),
                failed: !!route?.classList.contains('failed'),
                background: route && getComputedStyle(route).backgroundColor,
                runs: [...card.querySelectorAll('.runs > .run-chip:not(.code, .route-chip)')]
                    .filter(visible).map(chip => chip.textContent),
            };
        })()""" % json.dumps('#board .card[data-slug="%s"]' % slug))

    def toggle(self, field):
        b = self.b
        selector = "#display-f-" + field
        b.js("document.querySelector('[data-slug=explicit-route] .card-title')"
             ".focus({preventScroll: true})")
        b.key("V", shift=True)
        b.wait("!document.getElementById('display-pop').hidden")
        b.js("document.querySelector(%r).scrollIntoView({block: 'nearest'})" % selector)
        b.click(*b.center(selector))
        b.key("Escape")
        b.wait("document.getElementById('display-pop').hidden")

    def test_route_chips_survive_hiding_runs(self):
        b = self.b
        for width, height in ((390, 844), (1024, 768), (1440, 900)):
            for scheme in ("light", "dark"):
                with self.subTest(width=width, scheme=scheme):
                    b.size(width, height, touch=width == 390)
                    b.cdp.call("Emulation.setEmulatedMedia", features=[
                        {"name": "prefers-color-scheme", "value": scheme},
                        {"name": "prefers-reduced-motion", "value": "reduce"},
                    ])
                    b.open("/?project=demo")
                    b.wait("!!document.querySelector('[data-slug=cannot-start] .route-chip.failed')")
                    if width == 390:
                        b.click(*b.center(".lane-tab.backlog"))
                        b.wait("document.querySelector('.lane-tab.backlog').getAttribute('aria-current') === 'true'")
                    routes_in_view = (
                        "[...document.querySelectorAll('#board .route-chip')].every(chip => {"
                        " const r = chip.getBoundingClientRect();"
                        " return r.width > 0 && r.left >= 0 && r.right <= innerWidth"
                        " && r.top >= 0 && r.bottom <= innerHeight; })"
                    )
                    b.wait(routes_in_view)
                    b.wait("!document.getElementById('board').matches('[data-hide~=runs], [data-hide~=git]')")
                    slugs = ("explicit-route", "cannot-start", "default-route")
                    before = {slug: self.card(slug) for slug in slugs}
                    self.assertEqual(before["explicit-route"]["route"], "gpt-6.2-sol")
                    self.assertTrue(before["explicit-route"]["routeVisible"])
                    self.assertEqual(before["cannot-start"]["route"], "opus-cli")
                    self.assertTrue(before["cannot-start"]["routeVisible"])
                    self.assertTrue(before["cannot-start"]["failed"])
                    self.assertEqual(before["cannot-start"]["runs"], ["Last run failed", "Rework 1"])
                    self.assertIsNone(before["default-route"]["route"])
                    b.shot("runs-shown-%d-%s" % (width, scheme))

                    self.toggle("runs")
                    b.wait("document.getElementById('board').matches('[data-hide~=runs]')")
                    for slug in slugs:
                        self.assertEqual(self.card(slug), dict(before[slug], runs=[]), slug)
                    self.assertLessEqual(b.js("document.documentElement.scrollWidth"), width)
                    b.wait(routes_in_view)
                    b.shot("runs-hidden-%d-%s" % (width, scheme))

                    self.toggle("git")
                    b.wait("document.getElementById('board').matches('[data-hide~=git]')")
                    for slug in slugs:
                        self.assertEqual(self.card(slug), dict(before[slug], runs=[]), slug)

                    self.toggle("runs")
                    b.wait("!document.getElementById('board').matches('[data-hide~=runs]')")
                    for slug in slugs:
                        self.assertEqual(self.card(slug), before[slug], slug)
                    self.toggle("git")
