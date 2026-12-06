"""Sprint 25 board journeys using the board_shots Chrome/CDP client."""

import contextlib
from contextlib import ExitStack
import itertools
import json
import os
import sys
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, model_registry, model_slots, needs_ask, routing, runs
from scripts.qa.board_qa import Board, ROOT, THEMES, WIDTHS, chrome_path
from tests.qa.test_cli_sprint25 import MODEL, Sprint25Fixture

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

    def test_display_hides_only_run_badges_in_the_viewport_matrix(self):
        b = self.board
        cards = ("explicit", "missing-runner", "ordinary")
        heights = "[...document.querySelectorAll('.card')].map(c => [c.dataset.slug, c.offsetHeight])"
        badge = b.card_sel("explicit", part=".run-chip.running")
        for width, theme in MATRIX:
            with self.subTest(width=width, theme=theme):
                b.open(width=width, theme=theme)
                b.wait("!!document.querySelector(" + json.dumps(badge) + ")")
                self.assertTrue(b.visible(badge))
                before = b.js(heights)
                display = "#display-btn"
                if not b.visible(display):
                    b.click("#filters-toggle")
                b.click(display)
                b.click("#display-f-runs")
                b.wait("document.querySelector('#board').dataset.hide?.split(' ').includes('runs')")
                self.assertFalse(b.visible(badge))
                self.assertEqual([b.visible(b.card_sel(slug, part=".route-chip"))
                                  for slug in cards], [True, True, False])
                self.assertTrue(b.visible(b.card_sel("missing-runner", part=".route-chip.failed")))
                self.assertEqual(b.js(heights), before)
                b.key("Escape")
                if width == 390 and b.visible("#filters-toggle"):
                    b.key("Escape")
                b.into_view(b.card_sel("explicit"))
                b.shot(f"display-hidden-{width}-{theme}")
                if not b.visible("#display-f-runs"):
                    if not b.visible(display):
                        b.click("#filters-toggle")
                    b.click(display)
                b.click("#display-f-runs")
                b.wait("!document.querySelector('#board').dataset.hide?.split(' ').includes('runs')")

    def test_idle_pool_rows_show_the_shared_pool_first(self):
        b = self.board
        with contextlib.closing(db.connect(b.db_path)) as conn:
            db.add_sprint(conn, P, "Pool QA")
            db.start_sprint(conn, P, "Pool QA")
            db.add_task(conn, P, "pool-shared", "Ready shared task", sprint="Pool QA")
            db.add_task(conn, P, "pool-named", "Ready Codex task",
                        sprint="Pool QA", model=SOL)
            model_slots.set_count(conn, P, SOL, 2)
        for width, theme in itertools.product((390, 1440), THEMES):
            with self.subTest(width=width, theme=theme):
                b.open(width=width, theme=theme)
                b.wait("document.querySelectorAll('#idle-slots:not([hidden]) .idle-slots-count').length === 2")
                rows = b.js("""[...document.querySelectorAll('#idle-slots .idle-slots-count')]
                    .map(row => [row.textContent, row.getBoundingClientRect().right])""")
                self.assertIn("shared worker slots free, 1 task ready", rows[0][0])
                self.assertIn(f"{SOL} worker slots free, 1 task ready for it", rows[1][0])
                self.assertTrue(all(right <= width for _, right in rows), rows)
                self.no_overflow()
                b.into_view("#idle-slots")
                b.shot(f"idle-pools-{width}-{theme}")
        with contextlib.closing(db.connect(b.db_path)) as conn:
            model_slots.set_count(conn, P, SOL, None)
        b.reload()
        b.wait("document.querySelectorAll('#idle-slots .idle-slots-count').length === 1")
        self.assertRegex(b.text("#idle-slots .idle-slots-count"),
                         r"\d of 3 worker slots free, 2 tasks ready")

    def test_show_all_exposes_the_last_question_and_choices(self):
        b = self.board
        with contextlib.closing(db.connect(b.db_path)) as conn:
            for i in range(8):
                slug = f"show-all-{i}"
                db.add_task(conn, P, slug, f"QA question {i}")
                needs_ask.ask(conn, P, slug, {"questions": [{
                    "question": f"Which layout for slot {i}?",
                    "header": "Layout",
                    "options": [{"label": "Compact", "description": "Use fewer lines"},
                                {"label": "Expanded", "description": "Use more lines"}],
                }]})
        row = "#needs-list > li:last-child"
        b.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                   source="sessionStorage.removeItem('pm-needs-expanded')")
        for width, theme in itertools.product((390, 1024), THEMES):
            with self.subTest(width=width, theme=theme):
                b.open(width=width, theme=theme)
                self.tab_to("#needs-more")
                b.key("Enter")
                b.wait("!!document.querySelector('#needs-more[aria-expanded=true]')")
                b.click("#needs-list > li:nth-last-child(2) .needs-choice")
                b.wait("!!document.querySelector('#needs-list li.is-open form')")
                b.js(f"document.querySelector('{row}').scrollIntoView({{block:'end'}})")
                b.settle()
                geometry = b.js(f"""(() => {{
                    const row = document.querySelector('{row}');
                    const list = row.parentElement;
                    const r = row.getBoundingClientRect();
                    const clip = list.getBoundingClientRect();
                    const strip = list.closest('.needs-strip').getBoundingClientRect();
                    const top = Math.max(0, clip.top, strip.top);
                    const bottom = Math.min(innerHeight, strip.bottom,
                        getComputedStyle(list).overflowY === 'visible'
                            ? clip.bottom : clip.top + list.clientHeight);
                    return [r.top, r.bottom, top, bottom];
                }})()""")
                top, bottom, visible_top, visible_bottom = geometry
                self.assertGreaterEqual(top + 1, visible_top, geometry)
                self.assertLessEqual(bottom, visible_bottom + 1, geometry)
                self.assertTrue(b.js(f"""[...document.querySelectorAll('{row} .needs-choice')]
                    .every(button => {{
                        const r = button.getBoundingClientRect();
                        return button.contains(document.elementFromPoint(
                            r.x + r.width / 2, r.y + r.height / 2));
                    }})"""))
                self.no_overflow()
                b.shot(f"needs-last-{width}-{theme}")

    def test_codex_model_form_by_keyboard(self):
        b = self.board
        fake = b.tmp / "bin/codex"
        calls = b.tmp / "model-calls"
        calls.touch()
        fake.write_text(f"""#!{sys.executable}
import json, sys
args = sys.argv[1:]
with open({str(calls)!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if args == ["--version"]:
    print("codex-cli 0.0.0-qa")
elif args == ["login", "status"]:
    print("Logged in using ChatGPT")
elif args[:2] == ["debug", "models"]:
    print(json.dumps({{"models": [{{"slug": "qa-board-model", "display_name": "QA Board Model",
        "visibility": "list", "supported_in_api": True, "priority": 1}}]}}))
else:
    sys.exit(97)
""")
        for width, theme in itertools.product((390, 1440), THEMES):
            with self.subTest(width=width, theme=theme):
                name = f"qa-default-{width}-{theme}"
                b.open("/settings/models", width=width, theme=theme)
                b.wait("!!document.querySelector('#model-add')")
                self.tab_to("#model-add")
                b.key("Enter")
                b.wait("document.activeElement.name === 'mf-provider'")
                b.key("ArrowRight")
                b.key("ArrowRight")
                self.assertTrue(b.js("document.activeElement.value === 'codex'"))
                self.assertIn("Codex (the codex program)", b.text(".model-form"))
                self.assertIn("full file and network access", b.text(".mf-codex-note"))
                self.assertFalse(b.js("document.querySelector('#mf-model_id').required"))
                b.shot(f"codex-form-{width}-{theme}")
                self.tab_to("#mf-name")
                b.type(name)
                self.tab_to('[data-field="model_id"] button:last-of-type')
                self.assertEqual(b.active()["text"], "Find Codex's models")
                b.key("Enter")
                b.wait("document.querySelector('.mf-codex-list')?.textContent.includes('QA Board Model')")
                b.into_view(".mf-codex-list")
                b.shot(f"codex-found-{width}-{theme}")
                if width == 390 and theme == "light":
                    self.tab_to(".mf-codex-find > button")
                    b.key("Enter")
                    b.wait("!!document.querySelector('.mf-codex-confirm')")
                    self.assertEqual(b.active()["text"], "Cancel")
                    status, _ = b.api("GET", "/api/models/qa-board-model")
                    self.assertEqual(status, 404)
                    b.key("Tab")
                    self.assertEqual(b.active()["text"], "Register 1 model")
                    b.key("Enter")
                    b.wait("document.querySelector('.mf-codex-status')?.textContent.startsWith('Registered')")
                    rc, row = b.api("GET", "/api/models/qa-board-model")
                    self.assertEqual(rc, 200, row)
                    self.assertEqual(row["runner"], "codex")
                self.tab_to(".mf-actions .primary")
                b.key("Enter")
                b.wait(f"document.querySelector('.model-result')?.textContent.includes('Added {name}')")
                rc, row = b.api("GET", f"/api/models/{name}")
                self.assertEqual(rc, 200, row)
                self.assertEqual((row["runner"], row["model_id"]), ("codex", ""))
                self.tab_to(".mf-actions button:first-of-type")
                self.assertEqual(b.active()["text"], "Test")
                b.key("Enter")
                b.wait("document.querySelector('.model-result')?.textContent.includes('logged in')")
                self.assertIn("Codex uses its default", b.text(".model-result"))
                self.no_overflow()
                b.shot(f"codex-tested-{width}-{theme}")
        commands = [json.loads(line) for line in calls.read_text().splitlines()]
        self.assertIn(["--version"], commands)
        self.assertIn(["login", "status"], commands)
        self.assertTrue(any(argv[:2] == ["debug", "models"] for argv in commands))
        self.assertFalse(any("exec" in argv for argv in commands))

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


@unittest.skipUnless(os.getenv("PM_BROWSER_TESTS") == "1" and chrome_path(),
                     "set PM_BROWSER_TESTS=1 with Chrome installed")
class Sprint25WorkerFailureBoard(Sprint25Fixture):
    def test_last_runner_error_is_quoted_on_the_board_and_in_worker_ps(self):
        cases = {
            "codex-turn": ("codex", [
                {"type": "error", "message": "QA earlier failure"},
                {"type": "turn.failed", "error": {"message": "QA latest <em>failure</em>\nmore detail"}},
            ]),
            "codex-error": ("codex", [
                {"type": "turn.failed", "error": {"message": "QA earlier failure"}},
                {"type": "error", "message": "QA latest <em>failure</em>\nmore detail"},
            ]),
            "claude-error": ("claude", [
                {"type": "result", "is_error": True, "result": "QA earlier failure"},
                {"type": "result", "is_error": True, "result": "QA latest <em>failure</em>\nmore detail"},
            ]),
            "command-error": ("command", [
                "QA earlier failure", "Error: QA latest <em>failure</em> more detail",
            ]),
        }
        expected = {}
        self.model()
        self.pm("model", "add", "qa-claude", "--provider", "anthropic",
                "--runner", "claude", "--model-id", "opus")
        binary = self.fake.with_name("qa-command")
        self.pm("model", "add", "qa-command", "--provider", "anthropic",
                "--runner", "command", "--model-id", "qa-shell",
                "--option", "command=" + json.dumps([str(binary)]))
        for slug, (runner, lines) in cases.items():
            with self.subTest(slug=slug):
                payload = "\n".join(line if isinstance(line, str) else json.dumps(line)
                                    for line in lines)
                runner_bin = self.fake.with_name(runner if runner != "command" else "qa-command")
                runner_bin.write_text(f"""#!{sys.executable}
import sys
if sys.argv[1:] == ["login", "status"]:
    print("Logged in using ChatGPT")
elif sys.argv[1:] == ["--version"]:
    print("codex-cli 0.0.0-qa")
else:
    print({payload!r})
    sys.exit(1)
""")
                runner_bin.chmod(0o755)
                self.add(slug)
                model = MODEL if runner == "codex" else f"qa-{runner}"
                self.launch(slug, model, env={"PM_CLAUDE_BIN": str(runner_bin)})
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    run, = self.j("run", "list", slug)["runs"]
                    if run["finished"]:
                        break
                    time.sleep(0.05)
                error = "QA latest <em>failure</em> more detail"
                if runner == "command":
                    error = "Error: " + error
                expected[slug] = f'"{error}"'
                self.assertIn(expected[slug], self.pm("worker", "ps").stdout)
                run, = self.j("run", "list", slug)["runs"]
                self.assertEqual(run["outcome"], "failed")
                self.assertIn(expected[slug], run["verdict"])
                self.assertNotIn("QA earlier failure", run["verdict"])
                self.assertNotIn("\n", run["verdict"])

        def worker_data(conn):
            with contextlib.closing(sqlite3.connect(self.db)) as source:
                source.backup(conn)

        with mock.patch.dict(os.environ, {"HOME": self.env["HOME"], "PM_SECRETS": "file"}):
            with Board(offline=True, seed_fn=worker_data,
                       shots=os.environ.get("QA_SHOTS_DIR")) as board:
                for slug, quotation in expected.items():
                    with self.subTest(card=slug):
                        board.open(project="qa", width=1440)
                        board.click(board.card_sel(slug, "qa"))
                        row = "#detail-runs tbody tr"
                        board.wait(f"!!document.querySelector('{row} .verdict')")
                        self.assertIn(quotation, board.text(row + " .verdict"))
                        self.assertFalse(board.visible(row + " .verdict em"))
                        board.into_view(row)
                        board.shot("worker-" + slug)
