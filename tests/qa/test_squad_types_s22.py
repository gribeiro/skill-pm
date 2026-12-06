"""Sprint 22 acceptance probes using the public CLI and a disposable Chrome board."""

import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))
from board_pages_qa import Harness, PROJECT  # noqa: E402


TYPE_FILE = """---
description: Publish the festival programme.
delivers: document
review: checklist, user
{check}---
## Lead

Schedule the premiere. <b data-s22-probe>Literal lead text</b>

## Worker

Credit the photographer.

## Done when

- The printer has approved a proof.
"""


def git(cwd, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=QA", "-c", "user.email=qa@example.test", *args],
        cwd=cwd, text=True, stderr=subprocess.STDOUT, timeout=30).strip()


class SquadTypesSprint22CLI(unittest.TestCase):
    def setUp(self):
        world = tempfile.TemporaryDirectory(prefix="s22-types-")
        self.addCleanup(world.cleanup)
        self.top = Path(world.name).resolve()
        self.repo = self.top / "festival"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        git(self.repo, "commit", "--allow-empty", "-m", "Festival")
        self.home = self.top / "home"
        self.types = self.home / "pm" / "templates" / "squads"
        self.types.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("PM_", "CODEX_", "CLAUDE_CODE_",
                                         "ANTIGRAVITY_")) and k != "CLAUDECODE"}
        self.stub = self.top / "never-launch"
        self.stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        self.stub.chmod(0o755)
        self.env.update(HOME=str(self.home), PM_HOME=str(self.home / "pm"),
                        PM_DB=str(self.home / "pm" / "pm.db"), PM_SECRETS="file",
                        PM_INSIGHTS_AUTO="0", PM_CLAUDE_BIN=str(self.stub),
                        GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="user.name",
                        GIT_CONFIG_VALUE_0="QA", GIT_CONFIG_KEY_1="user.email",
                        GIT_CONFIG_VALUE_1="qa@example.test")

    def pm(self, *args, rc=0, env=None, cwd=None):
        result = subprocess.run(
            [sys.executable, str(ROOT / "bin" / "pm"), *args],
            env=dict(self.env, **(env or {})), cwd=cwd or self.repo,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, rc, (args, result.stdout, result.stderr))
        return result.stdout + result.stderr

    def json_pm(self, *args, **kwargs):
        # Git and pm may print progress on stderr. JSON responses are one object.
        out = self.pm("--json", *args, **kwargs)
        return json.JSONDecoder().raw_decode(out)[0]

    def trusted(self, *args):
        return self.pm(*args, env={"PM_PLUGIN_TRUST": "1"})

    def branch(self, slug, squad="press"):
        self.pm("task", "add", slug, slug, "--squad", squad)
        self.pm("task", "move", slug, "in_progress", "--branch", "pm/" + slug,
                "--owner", "worker")
        wt = self.top / slug
        git(self.repo, "worktree", "add", "-b", "pm/" + slug, str(wt))
        (wt / (slug + ".txt")).write_text("Programme\n", encoding="utf-8")
        git(wt, "add", ".")
        git(wt, "commit", "-m", slug)
        return wt

    def test_built_in_types_and_custom_grant_lifecycle(self):
        for name, delivery in {"build": "branch", "qa": "branch",
                               "design": "document", "research": "document",
                               "writing": "document"}.items():
            with self.subTest(name=name):
                out = self.pm("squad", "type", "show", name)
                for field in ("## Lead", "## Worker", "## Done when", "delivers: " + delivery):
                    self.assertIn(field, out)
        path = self.types / "programme.md"
        path.write_text(TYPE_FILE.format(check="needs: web\n"), encoding="utf-8")
        self.pm("squad", "add", "press", "--scope", "*.txt")
        self.assertIn("accept programme", self.pm("squad", "update", "press",
                                                   "--type", "programme", rc=2))
        self.assertIn("PM_AGENT", self.pm("squad", "type", "accept", "programme",
                                         rc=2, env={"PM_AGENT": "1", "PM_PLUGIN_TRUST": "1"}))
        accepted = self.trusted("squad", "type", "accept", "programme")
        self.assertIn(path.read_text(encoding="utf-8").strip(), accepted)
        original_digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        self.pm("squad", "update", "press", "--type", "programme")
        self.assertIn("grant press web", self.pm("squad", "launch", "press", "--dry-run",
                                                 "--goal", "Publish", rc=2))
        self.assertIn("PM_AGENT", self.pm("squad", "grant", "press", "web", rc=2,
                                         env={"PM_AGENT": "1", "PM_PLUGIN_TRUST": "1"}))
        self.trusted("squad", "grant", "press", "web")
        self.pm("task", "add", "fold", "Fold the programme", "--squad", "press")
        brief = self.top / "brief.txt"
        brief.write_text("Fold the programme.\n", encoding="utf-8")
        lead = self.json_pm("squad", "launch", "press", "--dry-run", "--goal", "Publish")
        worker = self.json_pm("worker", "launch", "fold", "--brief", str(brief),
                              "--model", "sonnet", "--runner", "claude", "--dry-run")
        for data in (lead, worker):
            argv = data["argv"]
            self.assertEqual(argv[argv.index("--tools") + 1].split(",")[-2:],
                             ["WebFetch", "WebSearch"])
            self.assertIn("WebFetch", argv[argv.index("--allowedTools") + 1:])
            self.assertIn("WebSearch", argv[argv.index("--allowedTools") + 1:])
        self.assertIn("Schedule the premiere", str(lead["argv"]))
        self.assertIn("Credit the photographer",
                      self.pm("squad", "type", "brief", "--task", "fold"))
        path.write_text(path.read_text(encoding="utf-8").replace("premiere", "encore"),
                        encoding="utf-8")
        digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        refused = self.pm("squad", "launch", "press", "--dry-run", "--goal", "Publish", rc=2)
        for text in ("changed", original_digest, digest):
            self.assertIn(text, refused)
        self.assertIn(digest, self.trusted("squad", "type", "accept", "programme"))

    def test_check_selection_and_user_acceptance(self):
        marker = self.top / "checks"
        check = "printf 'type\\n' >> " + shlex.quote(str(marker))
        project = "printf 'project\\n' >> " + shlex.quote(str(marker))
        (self.types / "programme.md").write_text(TYPE_FILE.format(check=f"check: {check}\n"),
                                                  encoding="utf-8")
        self.pm("project", "set", "--base", "main", "--test-cmd", project)
        self.trusted("squad", "type", "accept", "programme")
        self.pm("squad", "add", "press", "--scope", "*.txt", "--type", "programme")
        wt = self.branch("poster")
        self.assertIn("from type programme", self.pm("test", str(wt)))
        self.assertIn("printer has approved", self.pm("review", "poster"))
        self.assertIn("review: user", self.pm("merge", "poster", "--into", "squad/press",
                                              "--force", rc=2))
        self.assertEqual(marker.read_text().splitlines(), ["type"] * 2)
        self.pm("task", "move", "poster", "review", "--owner", "you")
        self.pm("task", "answer", "poster", "--choice", "Merge it", rc=2,
                env={"PM_AGENT": "1"})
        self.pm("task", "answer", "poster", "--choice", "Merge it")
        self.pm("merge", "poster", "--into", "squad/press")
        self.pm("squad", "integrate", "press", "--no-serve")
        self.assertEqual(marker.read_text().splitlines(), ["type"] * 4)
        self.assertEqual(self.json_pm("task", "show", "poster")["status"], "done")

        another = self.branch("invite")
        git(another, "checkout", "--detach")
        self.pm("test", str(another), "--task", "invite")
        self.assertEqual(marker.read_text().splitlines(), ["type"] * 5)
        lead = self.json_pm("squad", "launch", "press", "--dry-run", "--goal", "Print")
        brief = self.top / "brief.txt"
        brief.write_text("Print the tickets.\n", encoding="utf-8")
        worker = self.json_pm("worker", "launch", "invite", "--brief", str(brief),
                              "--model", "sonnet", "--runner", "claude", "--dry-run")
        for data in (lead, worker):
            self.assertFalse(any(item.startswith("Bash(printf") for item in data["argv"]))
        self.pm("squad", "update", "press", "--type", "build")
        self.pm("merge", "--prepare", "invite")
        self.assertEqual(marker.read_text().splitlines(), ["type"] * 5 + ["project"])

    def test_plain_folder_reads_but_requires_explicit_project_for_agent_writes(self):
        plain = self.top / "unexpected"
        plain.mkdir()
        kept = plain / "programme.txt"
        kept.write_text("Keep me\n", encoding="utf-8")
        self.assertIsNone(self.json_pm("orient", cwd=plain)["git"])
        self.assertIn("init-repo", self.pm("orient", cwd=plain))
        self.pm("task", "add", "stray", "Wrong folder", cwd=plain, rc=2,
                env={"PM_AGENT": "1"})
        self.pm("project", "init-repo", cwd=plain, rc=2, env={"PM_AGENT": "1"})
        self.assertFalse((plain / ".git").exists())
        self.assertIs(self.json_pm("status", cwd=plain)["exists"], False)
        for parts, service in ((("Dropbox", "festival"), "Dropbox"),
                               (("Library", "Mobile Documents", "festival"), "iCloud Drive")):
            synced = self.home.joinpath(*parts)
            synced.mkdir(parents=True)
            self.assertEqual(self.json_pm("orient", cwd=synced)["synced"]["service"], service)
        before = kept.stat()
        self.pm("project", "init-repo", cwd=plain, env={"PM_PLUGIN_TRUST": "1"})
        self.assertEqual(git(plain, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(kept.read_text(), "Keep me\n")
        self.assertEqual((kept.stat().st_mode, kept.stat().st_mtime_ns),
                         (before.st_mode, before.st_mtime_ns))
        self.assertEqual(git(plain, "show", "HEAD:programme.txt"), "Keep me")
        self.assertEqual(git(plain, "status", "--porcelain"), "")


    def test_kb_setup_names_the_install_link_and_the_checkout(self):
        self.pm("project", "set", "--goal", "Festival")
        self.assertIn("pm runs from a checkout that is not the installed app",
                      self.pm("kb", "show", "setup"))
        install_dir = self.home / ".skillpm"
        install_dir.mkdir()
        (install_dir / "app").symlink_to(ROOT, target_is_directory=True)
        self.pm("kb", "setup")
        self.assertIn("pm runs from the installed app",
                      self.pm("kb", "show", "setup"))


def seed_squad_types(conn, tmp, repo):
    from pmtool import prefs, squads

    templates = tmp / "home" / "templates" / "squads"
    templates.mkdir(parents=True)
    (templates / "programme.md").write_text(TYPE_FILE.format(check=""), encoding="utf-8")
    squads.add_squad(conn, PROJECT, "press", goal="Print a programme", scope=["*.txt"])
    prefs.set_pref(conn, "project", "squad.press.type", "programme", PROJECT)
    return {}


@unittest.skipUnless(os.environ.get("PM_BROWSER_TESTS") == "1", "requires headless Chrome")
class SquadTypesSprint22Chrome(unittest.TestCase):
    def test_unaccepted_type_on_list_and_in_keyboard_disclosure(self):
        row = '#squads-grid [data-squad="press"]'
        button = '#sq-type-btn'
        box = '#sq-type-box'
        with Harness(out=os.environ.get("QA_SHOTS_DIR"), extra_seed=seed_squad_types) as browser:
            browser.goto("/squad/press", width=1440, theme="light")
            code, needs = browser.api("GET", "/api/needs?project=" + PROJECT)
            self.assertEqual(code, 200)
            setup = next(item for item in needs["items"] if item["key"] == "setup:press")
            self.assertTrue(setup["read_only"])
            self.assertFalse(setup["questions"])
            self.assertEqual(setup["command"], "pm squad type accept programme")
            browser.wait("!!document.querySelector('.needs-setup-row')")
            self.assertIn(setup["command"], browser.text(".needs-setup-row"))
            self.assertTrue(browser.visible(".needs-setup-row"))
            browser.center(".needs-setup-row")
            browser.shot("needs-you-1440-light")

            for width in (390, 1024, 1440):
                for theme in ("light", "dark"):
                    with self.subTest(width=width, theme=theme):
                        browser.goto("/squads", width=width, theme=theme)
                        browser.wait(f"!!document.querySelector('{row} .sq-type-word')")
                        self.assertEqual(browser.text(row + " .sq-type-word"), "programme")
                        self.assertEqual(browser.attr(row + " .sq-act", "aria-disabled"), "true")
                        self.assertIn("pm squad type accept programme", browser.text(row))
                        browser.shot(f"squads-{width}-{theme}")
                        browser.goto("/squad/press")
                        browser.wait(f"!!document.querySelector('{button}')")
                        self.assertIn("programme", browser.text(button))
                        self.assertEqual(browser.attr(button, "aria-expanded"), "false")
                        browser.click(button)
                        self.assertEqual(browser.attr(button, "aria-expanded"), "true")
                        browser.wait(f"!!document.querySelector('{box} .sq-type-h')")
                        self.assertIn("Credit the photographer", browser.text(box))
                        self.assertIn("<b data-s22-probe>Literal lead text</b>", browser.text(box))
                        self.assertIn("The printer has approved a proof.", browser.text(box))
                        self.assertFalse(browser.exists("[data-s22-probe]"))
                        self.assertTrue(browser.js(
                            "document.documentElement.scrollWidth <= window.innerWidth + 1"))
                        self.assertTrue(any(
                            node.get("role", {}).get("value") == "region"
                            and node.get("name", {}).get("value") == "Squad type programme"
                            for node in browser.ax_nodes()))
                        browser.shot(f"squad-press-{width}-{theme}")
                        browser.focus(button)
                        browser.key(" ")
                        self.assertEqual(browser.attr(button, "aria-expanded"), "false")
