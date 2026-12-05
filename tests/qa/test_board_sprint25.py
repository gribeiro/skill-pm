"""Sprint 25 board journeys using the board_shots Chrome/CDP client."""

from contextlib import ExitStack
import itertools
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import db, model_registry, needs_ask, routing, runs
from scripts.qa.board_qa import Board, ROOT, THEMES, WIDTHS, chrome_path

SOL = "gpt-6.2-sol"
MATRIX = tuple(itertools.product(WIDTHS, THEMES))
P = "shop"


def seed(conn):
    db.upsert_project(conn, P, goal="Sprint 25 QA", max_workers=3)
    db.upsert_project(conn, "blog", goal="Second project")
    db.add_task(conn, "blog", "blog-post", "Blog-only work")
    model_registry.add(conn, SOL, provider="openai", runner="codex", model_id=SOL)
    model_registry.add(conn, "missing", provider="anthropic", runner="claude", model_id="opus")
    routing.add_rule(conn, P, SOL, labels=["codex"])
    for slug, kwargs in (
        ("explicit", {"model": SOL}),
        ("rule", {"labels": ["codex"]}),
        ("ordinary", {}),
        ("missing-runner", {"model": "missing"}),
        ("receipt", {}),
        ("another-receipt", {}),
    ):
        db.add_task(conn, P, slug, slug.capitalize(), **kwargs)
    for slug in ("receipt", "another-receipt"):
        db.update_task(conn, P, slug, status="review", owner="you",
                       branch=f"pm/{slug}")
        needs_ask.answer(conn, P, f"task:{slug}", [{"selected": ["Merge it"]}])
    runs.start_run(conn, P, "explicit", model="opus")
    runs.finish_run(conn, P, "explicit", "failed")
    runs.start_run(conn, P, "explicit", model=SOL,
                   extra={"runner": "codex", "routed_model": "opus"})


@unittest.skipUnless(os.getenv("PM_BROWSER_TESTS") == "1" and chrome_path(),
                     "set PM_BROWSER_TESTS=1 with Chrome installed")
class Sprint25Board(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = stack.enter_context(tempfile.TemporaryDirectory(prefix="s25-browser-home-"))
        stack.enter_context(mock.patch.dict(os.environ, {
            "HOME": home, "PM_SECRETS": "file", "PM_INSIGHTS_AUTO": "0",
        }))
        self.board = stack.enter_context(Board(
            offline=True, seed_fn=seed,
            shots=Path(os.environ["QA_SHOTS_DIR"]) if os.getenv("QA_SHOTS_DIR")
            else None))
        # Routing can find this executable but the browser never launches it.
        fake = self.board.tmp / "bin/codex"
        fake.write_text("#!/bin/sh\nexit 97\n")
        fake.chmod(0o755)
        stack.enter_context(mock.patch.dict(os.environ, {
            "PM_CODEX_BIN": str(fake),
            "PATH": f"{fake.parent}:/usr/bin:/bin:/usr/sbin:/sbin",
        }))

    def tab_to(self, selector, limit=100):
        b = self.board
        for _ in range(limit):
            if b.js(f"document.activeElement.matches({json.dumps(selector)})"):
                return
            b.key("Tab")
        self.fail(f"Keyboard could not reach {selector}, last stop: {b.active()}")

    def no_overflow(self):
        self.assertLessEqual(self.board.js(
            "document.documentElement.scrollWidth - innerWidth"), 0)

    def test_cards_and_run_sheet_at_all_sizes(self):
        b = self.board
        chip = {slug: b.card_sel(slug, part=".route-chip") for slug in (
            "explicit", "rule", "ordinary", "missing-runner")}
        for width, theme in MATRIX:
            with self.subTest(width=width, theme=theme):
                b.open(width=width, theme=theme)
                q = json.dumps(chip["explicit"])
                b.wait(f"!!document.querySelector({q})")
                self.no_overflow()
                for slug in ("explicit", "rule"):
                    self.assertIn("Codex", b.text(chip[slug]))
                    self.assertIn(SOL, b.text(chip[slug]))
                self.assertTrue(b.js("!!document.querySelector(" +
                                     json.dumps(chip["missing-runner"] + ".failed") + ")"))
                self.assertFalse(b.visible(chip["ordinary"]))
                b.into_view(chip["explicit"])
                b.shot(f"route-{width}-{theme}")
                b.click(b.card_sel("explicit"))
                b.wait("document.querySelector('#detail-runs .run-model')?.textContent"
                       ".includes('gpt-6.2-sol (codex)')")
                models = b.js("[...document.querySelectorAll('#detail-runs .run-model')]"
                              ".map(n => n.textContent)")
                self.assertIn("routed to opus", models[0])
                self.assertEqual(models[1], "opus")
                b.into_view("#detail-runs .runs-table")
                b.shot(f"runs-{width}-{theme}")

    def test_route_chip_stays_on_one_line_when_run_badges_are_hidden(self):
        b = self.board
        chip = b.card_sel("explicit", part=".route-chip")
        badge = b.card_sel("explicit", part=".run-chip.running")
        card = '.card[data-slug="explicit"]'
        measurements = {}
        for theme in THEMES:
            b.open(width=1024, theme=theme)
            b.wait(f"!!document.querySelector({json.dumps(chip)})")
            self.assertTrue(b.visible(badge))
            height = b.rect(card)["h"]
            measurements[theme] = {
                "model_y": b.rect(chip + " .route-model")["top"],
                "runner_y": b.rect(chip + " .route-how")["top"],
                "height": b.rect(chip)["h"],
            }
            b.click("#display-btn")
            b.click("#display-f-runs")
            b.wait("document.querySelector('#board').dataset.hide?.split(' ').includes('runs')")
            self.assertFalse(b.visible(badge))
            self.assertTrue(b.visible(chip))
            self.assertEqual(b.rect(card)["h"], height)
            b.click("#display-f-runs")
            b.wait("!document.querySelector('#board').dataset.hide?.split(' ').includes('runs')")
        (b.shots / "route-1024-metrics.json").write_text(json.dumps(measurements, indent=2))
        for measurement in measurements.values():
            self.assertAlmostEqual(measurement["model_y"], measurement["runner_y"], delta=1)

    def test_receipts_fold_by_keyboard_and_survive_reload(self):
        b = self.board
        toggle = ".needs-sent-toggle"
        for width, theme in MATRIX:
            with self.subTest(width=width, theme=theme):
                b.open(width=width, theme=theme)
                b.wait("!!document.querySelector('.needs-sent-toggle')")
                self.tab_to(toggle)
                self.assertTrue(b.js("document.activeElement.matches(':focus-visible')"))
                self.assertEqual(b.text(toggle), "Hide answers")
                b.key("Enter")
                b.wait("document.querySelector('.needs-sent-toggle')"
                       "?.textContent === 'Show 2 answers'")
                self.assertTrue(b.js("document.querySelector('#needs-sent-list').hidden"))
                self.assertEqual(b.js("document.activeElement.getAttribute('aria-expanded')"),
                                 "false")
                self.no_overflow()
                b.into_view(toggle)
                b.shot(f"receipts-folded-{width}-{theme}")
                b.reload()
                b.wait("document.querySelector('.needs-sent-toggle')"
                       "?.textContent === 'Show 2 answers'")
                b.click(toggle)
                b.wait("document.querySelector('.needs-sent-toggle')"
                       "?.textContent === 'Hide answers'")
                self.assertTrue(b.visible(".needs-undo"))
                self.assertEqual(b.js("document.querySelectorAll('#needs-sent-list .needs-undo')"
                                      ".length"), 2)
                b.shot(f"receipts-open-{width}-{theme}")

    def test_model_slots_use_keyboard_at_all_sizes(self):
        b = self.board
        for width, theme in MATRIX:
            with self.subTest(width=width, theme=theme):
                b.open("/settings/project", width=width, theme=theme)
                b.wait("document.querySelector('#set-model-slots-add')?.options.length > 1")
                self.tab_to("#set-model-slots-add")
                b.key("g")
                self.assertEqual(b.js("document.activeElement.value"), SOL)
                b.key("Tab")
                b.key("Enter")
                b.wait("document.activeElement.matches('.model-slots-row input')")
                b.type("4")
                b.key("Enter")
                b.wait("document.querySelector('.model-slots .settings-state')"
                       "?.textContent === 'Saved'")
                self.assertEqual(b.js("document.querySelector('.model-slots-row input').value"),
                                 "4")
                self.no_overflow()
                b.into_view(".model-slots")
                b.shot(f"slots-{width}-{theme}")
                self.tab_to(".model-slots-remove")
                b.key("Enter")
                b.wait("document.querySelector('.model-slots-list')?.hidden")
                self.assertEqual(b.js("document.activeElement.id"), "set-model-slots-add")

    def test_project_visibility_updates_picker_board_and_cli(self):
        b = self.board
        blog_picker = "Array.from(document.querySelector('#project').options).some(o => o.value === 'blog')"
        blog_card = b.card_sel("blog-post", "blog")
        checkbox = ".ph-row:first-child input"
        b.open("/settings/projects", width=1024)
        b.wait(f"!!document.querySelector({json.dumps(checkbox)}) && {blog_picker}")
        self.tab_to(checkbox)
        self.assertEqual(b.js("document.activeElement.labels[0].textContent"),
                         "Show blog on the board")
        b.key(" ")
        b.wait(f"!({blog_picker})")
        self.assertFalse(b.js("document.activeElement.checked"))
        b.shot("projects-hidden-1024-light")
        b.open("/", project="")
        b.wait(f"document.querySelector('#project')?.value === 'shop' && !({blog_picker})")
        self.assertFalse(b.visible(blog_card))
        b.reload()
        self.assertFalse(b.visible(blog_card))
        result = subprocess.run([str(ROOT / "bin/pm"), "-p", "blog", "task", "list"],
                                capture_output=True, text=True, timeout=10, check=True)
        self.assertIn("Blog-only work", result.stdout)
        b.open("/settings/projects", project="")
        self.tab_to(checkbox)
        b.key(" ")
        b.wait(blog_picker)
        b.open("/", project="")
        b.click("#project-combo")
        b.wait("document.querySelector('#project-combo[aria-expanded=true]')")
        b.key("Home")
        b.key("Enter")
        b.wait(f"!!document.querySelector({json.dumps(blog_card)})")
        self.assertTrue(b.visible(blog_card))
        b.shot("projects-restored-1024-light")
