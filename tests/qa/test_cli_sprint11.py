"""QA of Sprint 11's CLI and backend tasks (qa-s11-cli), plus re-tests of
the Sprint 10 bugs fixed since (qa-bug-inbox-limit-not-validated,
qa-bug-serial-tests-run-qa-suite).

Every test runs the worktree's ``bin/pm`` in a subprocess against a
throwaway ``PM_DB``/``PM_HOME``/``HOME`` and throwaway git repos (the
``S9Case`` / ``S10Case`` fixtures); nothing touches the real database
(~/.servicepm/pm.db; the old ~/.claude/pm/pm.db is frozen, and the guards
refuse both), the real HOME or the live board on port 8765 (merges
pass ``--no-serve``; servers are started with ``--port 0``). The request
assistant is tests/fake_assistant.py behind a ``claude`` name; product test
modules run in subprocesses with temp ``PM_DB``/``PM_HOME``/``HOME``. Files
of the repo are only read: the logo check runs on a temp copy.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_cli_sprint11.py'

Report: docs/qa/sprint-11/cli.md (one row per task and re-tested bug; each
class below names the slug it verifies).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.qa.test_cli_sprint9 import (PM, ROOT, S9Case, ServerMixin,
                                      proc_guard, read)
from tests.qa.test_cli_sprint10 import NODE, PY, S10Case, write_exe


def child_env(tmp):
    """os.environ for a child that runs product tests: temp DB and homes,
    no agent markers."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("CODEX_THREAD_ID", "CLAUDECODE", "PM_AGENT", "PM_DB", "PM_HOME")}
    home = os.path.join(tmp, "home")
    os.makedirs(home, exist_ok=True)
    env.update({"PM_DB": os.path.join(tmp, "pm.db"),
                "PM_HOME": os.path.join(tmp, "pmhome"), "HOME": home,
                "PM_SECRETS": "file", "TMPDIR": tmp,
                "PM_INSIGHTS_AUTO": "0"})  # no analyst at sprint close
    return env


def run_product_tests(tmp, names, timeout=900):
    """``python -m unittest NAMES`` in one process, as scripts/run_tests.py
    imports them (tests/ and the repo root on the path, bare module
    names)."""
    env = child_env(tmp)
    env.pop("PM_BROWSER_TESTS", None)
    env["PYTHONPATH"] = os.pathsep.join([os.path.join(ROOT, "tests"), ROOT])
    return proc_guard.run(
        [PY, "-m", "unittest", *names], cwd=os.path.join(ROOT, "tests"),
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        timeout=timeout)


class FakeAssistantMixin:
    """tests/fake_assistant.py as ``claude`` plus a ``pm`` shim on PATH."""

    def use_fake_assistant(self):
        fake = os.path.join(self.bin, "claude")
        with open(os.path.join(ROOT, "tests", "fake_assistant.py")) as f:
            write_exe(fake, "#!%s\n" % PY + f.read().split("\n", 1)[1])
        write_exe(os.path.join(self.bin, "pm"),
                  '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (PY, PM))
        self.env.update({"PM_CLAUDE_BIN": fake, "FAKE_ASSISTANT_MODE": "",
                         "PATH": self.bin + os.pathsep +
                         os.environ.get("PATH", "")})

    def settle(self, rid, timeout=90):
        def done():
            v = self.j("request", "show", str(rid))
            return v if v["phase"] != "running" and not v["request"][
                "pid"] else None
        return self.wait_for(done, timeout, "the fake assistant")


# ========================== the-pm-can-miss-board-requests-the-assistant-alr

class RequestsWaitingOnPm(S10Case, FakeAssistantMixin):
    def setUp(self):
        super().setUp()
        self.init_project()
        self.use_fake_assistant()

    def open_rows(self, flag="--open"):
        return {r["id"]: r for r in self.j("request", "list", flag)[
            "requests"]}

    def waiting(self):
        st = self.j("status")
        self.assertEqual(st["requests_waiting_on_pm"], st["requests_waiting"])
        return st["requests_waiting_on_pm"]

    def test_filed_tasks_stay_open_until_the_pm_replies(self):
        rid = self.j("request", "add", "Rename the Done lane")["request"]["id"]
        v = self.settle(rid)
        self.assertEqual(v["request"]["status"], "planned")
        slug = v["request"]["task_slugs"][0]
        rows = self.open_rows()
        self.assertEqual(list(rows), [rid])
        self.assertEqual(rows[rid]["waiting_reason"],
                         "1 task filed, not acknowledged")
        self.assertEqual(self.open_rows("--waiting"), rows)
        text = self.pm("request", "list", "--open")
        self.assertIn("#%d" % rid, text)
        self.assertIn("waiting on the PM since", text)
        w = self.waiting()
        self.assertEqual((w["count"], w["ids"]), (1, [rid]))
        st = self.j("status")
        self.assertEqual([t["slug"] for t in st["from_user_unstarted"]],
                         [slug])
        self.assertIn("Requests waiting on the PM: #%d" % rid,
                      self.pm("status"))
        self.assertEqual(self.j("orient")["project"]["requests_waiting"][
            "ids"], [rid])
        # The PM replies: no longer open, the request says the PM replied.
        self.pm("request", "reply", str(rid), "Planned for the next sprint.")
        self.assertEqual(self.open_rows(), {})
        self.assertEqual(self.waiting()["count"], 0)
        self.assertEqual(self.j("request", "show", str(rid))["pm_heard"],
                         "replied")
        self.assertEqual(self.pm("request", "list", "--open"),
                         "no requests waiting on the PM\n")
        # A worker run on the filed task: it is no longer "not started".
        self.pm("run", "start", slug)
        self.assertEqual(self.j("status")["from_user_unstarted"], [])

    def test_filed_tasks_closed_without_a_reply(self):
        rid = self.j("request", "add", "Rename the Done lane")["request"]["id"]
        self.settle(rid)
        self.assertIn(rid, self.open_rows())
        self.pm("request", "close", str(rid), "--status", "planned")
        self.assertEqual(self.open_rows(), {})
        v = self.j("request", "show", str(rid))
        # Since cli-fixes-s12 (53e8080, qa-bug-inbox-close-says-pm-replied)
        # the close's note is not a reply: it stays in the thread as kind
        # "close", out of pm_replies (updated by qa-s13-cli).
        self.assertEqual(v["pm_replies"], [])
        notes = [m for m in v["messages"] if m["kind"] == "close"]
        self.assertTrue(notes[-1]["body"].startswith("Closed as planned"),
                        v["messages"])

    def test_question_answered_stays_open_until_acknowledged(self):
        rid = self.j("request", "add", "Why is the export slow?",
                     "--no-assistant")["request"]["id"]
        out = self.j("request", "result", str(rid), "--data", json.dumps(
            {"understood": "You ask why the export is slow.",
             "answer": "It reads every row twice."}))
        self.assertEqual(out["status"], "answered")
        rows = self.open_rows()
        self.assertEqual(rows[rid]["waiting_reason"],
                         "answered by the assistant, not acknowledged")
        self.assertEqual(self.waiting()["ids"], [rid])
        self.pm("request", "ack", str(rid))
        self.assertEqual(self.open_rows(), {})
        self.assertEqual(self.waiting()["count"], 0)

    def test_failed_assistant_stays_open_until_closed(self):
        rid = self.j("request", "add", "Do X [crash]")["request"]["id"]
        v = self.settle(rid)
        self.assertTrue(v["failure"], v)
        rows = self.open_rows()
        self.assertEqual(list(rows), [rid])
        self.assertTrue(rows[rid]["waiting_reason"].startswith(
            "assistant failed ("), rows[rid]["waiting_reason"])
        self.assertEqual(self.waiting()["ids"], [rid])
        self.pm("request", "close", str(rid), "--status", "declined")
        self.assertEqual(self.open_rows(), {})
        # The close note: kind "close", not a reply since cli-fixes-s12
        # (53e8080; updated by qa-s13-cli).
        v = self.j("request", "show", str(rid))
        self.assertEqual(v["pm_replies"], [])
        self.assertEqual([m["body"] for m in v["messages"]
                          if m["kind"] == "close"], ["Closed as declined."])

    def test_skill_rereads_requests_waiting_and_unstarted_tasks(self):
        skill = read("skills", "pm", "SKILL.md")
        rules = skill[skill.index("## Autonomy rules"):
                      skill.index("## 0. Orient first")]
        for needle in ("requests_waiting", "from_user_unstarted",
                       "pm request list --waiting", "pm request reply",
                       "from-user"):
            self.assertIn(needle, rules)
        # Re-read before every decision and each time a worker lands.
        self.assertRegex(rules, r"re-read state \(including "
                                r"`requests_waiting`")
        self.assertNotIn("request list --open", skill)

    def test_lint_passes_a_subtask_of_a_parent_with_a_done_definition(self):
        self.pm("task", "add", "batch", "Batch", "--detail",
                "Small fixes.\n\nDone when: every sub-task is fixed.")
        self.pm("task", "add", "item", "Item", "--parent", "batch",
                "--detail", "The header wraps at 1440 px.")
        self.pm("task", "add", "bare", "Bare", "--detail", "No definition.")
        self.pm("task", "add", "kid", "Kid", "--parent", "bare", "--detail",
                "Nothing either.")
        d = self.j("task", "lint", "item")
        self.assertTrue(d["ok"], d)
        self.assertIn("1 task OK", self.pm("task", "lint", "item"))
        code, out, _ = self.run_pm("task", "lint", "kid")
        self.assertEqual(code, 1, out)
        self.assertIn("no done definition", out)


# ========================================================= merge-shows-flaky

FLAKY_ID = "tests.test_x.T.test_y"
FLAKY_CMD = ('echo "FLAKY: %s :: AssertionError: boom"; echo "FLAKY: %s :: '
             'again"; true' % (FLAKY_ID, FLAKY_ID))


class MergeShowsFlaky(S10Case):
    def setUp(self):
        super().setUp()
        self.init_project(FLAKY_CMD)

    def items(self):
        return [i for i in self.j("triage", "list", "--status", "all")[
            "items"] if i["title"] == "Flaky test: " + FLAKY_ID]

    def test_flaky_in_merge_output_filed_once(self):
        self.task_branch("a")
        d = self.j("merge", "a", "--no-push", "--no-serve")
        self.assertEqual(d["flaky"], [{"test": FLAKY_ID,
                                       "error": "AssertionError: boom"}])
        self.assertEqual(d["flaky_triage"][0]["action"], "created")
        (item,) = self.items()
        self.assertEqual(sorted(item["labels"]), ["flaky", "test"])
        self.assertIn("Seen 1 time", item["detail"])
        # The next merge: shown again (text), not filed twice.
        self.task_branch("b")
        out = self.pm("merge", "b", "--no-push", "--no-serve")
        self.assertIn("warning: flaky test %s (failed, then passed on a "
                      "retry): AssertionError: boom" % FLAKY_ID, out)
        self.assertIn("already in triage as #%d (seen 2 times)" % item["id"],
                      out)
        (item,) = self.items()
        self.assertIn("Seen 2 times", item["detail"])
        # A batch merge too.
        self.task_branch("c")
        self.task_branch("e")
        d = self.j("merge", "c", "e", "--no-push", "--no-serve")
        self.assertEqual([f["test"] for f in d["flaky"]], [FLAKY_ID])
        (item,) = self.items()
        self.assertIn("Seen 3 times", item["detail"])
        # --no-triage: shown, nothing filed or bumped.
        self.task_branch("f")
        d = self.j("merge", "f", "--no-push", "--no-serve", "--no-triage")
        self.assertEqual(len(d["flaky"]), 1)
        (item,) = self.items()
        self.assertIn("Seen 3 times", item["detail"])

    def test_squad_merge_and_integrate(self):
        self.pm("squad", "add", "web", "--goal", "web", "--scope", "web/**")
        self.task_branch("w")
        d = self.j("merge", "w", "--into", "squad/web", "--no-push",
                   "--no-serve")
        self.assertEqual(d["flaky"][0]["test"], FLAKY_ID)
        d = self.j("squad", "integrate", "web", "--no-push")
        self.assertEqual(d["flaky"][0]["test"], FLAKY_ID)
        self.assertEqual(len(self.items()), 1)

    def test_an_accepted_item_is_not_filed_again(self):
        self.task_branch("a")
        self.pm("merge", "a", "--no-push", "--no-serve")
        (item,) = self.items()
        self.pm("triage", "accept", str(item["id"]), "--slug", "fix-flaky")
        self.task_branch("b")
        d = self.j("merge", "b", "--no-push", "--no-serve")
        self.assertEqual(d["flaky_triage"][0]["action"], "commented")
        self.assertEqual(d["flaky_triage"][0]["task"], "fix-flaky")
        self.assertEqual(len([i for i in self.items()
                              if i["status"] in ("new", "snoozed")]), 0)

    def test_no_flaky_lines_no_key(self):
        self.init_project("true")
        self.task_branch("a")
        d = self.j("merge", "a", "--no-push", "--no-serve")
        self.assertNotIn("flaky", d)
        self.assertEqual(self.items(), [])


# ======================================================== plugins-doc-freeze

DOC_TOP = ("pmtool/", "tests/", "docs/", "scripts/", "examples/", "skills/",
           "bin/", "changes/")
# Named on purpose as what no longer exists: section 9.1's "was" column
# (files moved with git mv by plugins-builtin) and section 9.2 "The plan, as
# first written" (a test file name that was planned, not written).
HISTORICAL = {"pmtool/routes/burnup.py", "pmtool/static/burnup.js",
              "pmtool/static/css/160-burnup.css", "pmtool/routes/code.py",
              "pmtool/static/code.js", "pmtool/static/css/130-code.css",
              "tests/test_plugin_builtin_<name>.py"}


def doc_paths(text):
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in re.finditer(r"`([^`\s]+)`|\]\(([^)\s#]+)", line):
            tok = (m.group(1) or m.group(2)).rstrip(".,;:)\\")
            if tok.startswith(DOC_TOP) or tok in ("README.md", "CHANGELOG.md"):
                out.append((n, tok))
    return out


def path_exists(tok):
    tok = re.split(r"[*<>\[\]{}]", tok.rstrip("/"))[0].rstrip("/")
    return os.path.exists(os.path.join(ROOT, tok)) or os.path.exists(
        os.path.join(ROOT, "docs", "plugins", tok))


class PluginsDocFreeze(S10Case):
    def test_every_path_named_in_the_design_doc_exists(self):
        named = doc_paths(read("docs", "plugins", "design.md"))
        self.assertGreater(len(named), 40)
        missing = [(n, t) for n, t in named if not path_exists(t)]
        self.assertEqual({t for _, t in missing}, HISTORICAL, missing)
        text = read("docs", "plugins", "design.md").splitlines()
        for n, tok in missing:  # only in the "was" table or the old plan
            sec = [l for l in text[:n] if l.startswith("### ")][-1]
            self.assertIn(sec, ("### 9.1 As done (`plugins-builtin`)",
                                "### 9.2 The plan, as first written"),
                          (n, tok))

    def test_section_11_ships_verbatim_and_names_the_trust_switch(self):
        doc = read("docs", "plugins", "design.md")
        sec = doc[doc.index("## 11. A minimal complete plugin"):
                  doc.index("## 12.")]
        blocks = re.findall(r"```(?:json|python)\n(.*?)```", sec, re.S)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0], read("examples", "plugins", "freeze",
                                         "pm-plugin.json"))
        self.assertEqual(blocks[1], read("examples", "plugins", "freeze",
                                         "plugin.py"))
        self.assertIn("examples/plugins/hello/", sec)
        self.assertIn("PM_PLUGIN_TRUST=1", sec)
        self.assertNotRegex(doc, r"(?i)test-only (kernel )?flag")
        self.assertTrue(os.path.exists(os.path.join(
            ROOT, "tests", "test_plugin_example_freeze.py")))

    def test_the_freeze_session_of_section_11(self):
        self.init_project()
        self.pm("plugin", "add", os.path.join(ROOT, "examples", "plugins",
                                              "freeze"), "--enable")
        self.assertEqual(self.pm("freeze", "on", "--reason",
                                 "release candidate").strip(),
                         "demo is frozen: release candidate")
        self.task_branch("fix-login")
        self.assertEqual(self.j("task", "show", "fix-login")["status"],
                         "review")
        base = self.git(self.repo, "rev-parse", "main")
        err = self.fails("merge", "fix-login", "--no-push", "--no-serve")
        self.assertIn("merge refused by plugin freeze: demo is frozen "
                      "(release candidate); run `pm freeze off` to thaw", err)
        self.assertEqual(self.git(self.repo, "rev-parse", "main"), base)
        self.assertEqual(self.j("task", "show", "fix-login")["status"],
                         "review")
        self.assertEqual(self.pm("freeze", "off").strip(),
                         "demo is not frozen")
        self.pm("merge", "fix-login", "--no-push", "--no-serve")
        self.assertEqual(self.j("task", "show", "fix-login")["status"],
                         "done")


# =================================================== stale-burnup-code-paths

OLD_ROUTE = re.compile(r"/api/(" + "burn" + "up|" + "co" + r"de)\b")


class StaleBurnupCodePaths(unittest.TestCase):
    def test_no_old_route_outside_the_changelog(self):
        hits = []
        for top, dirs, files in os.walk(ROOT):
            rel = os.path.relpath(top, ROOT)
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__",
                                                    "node_modules")]
            for name in files:
                if not name.endswith((".py", ".md", ".js", ".css", ".html",
                                      ".json", ".sh", ".txt")):
                    continue
                path = os.path.normpath(os.path.join(rel, name))
                with open(os.path.join(ROOT, path), encoding="utf-8",
                          errors="replace") as f:
                    for n, line in enumerate(f, 1):
                        if OLD_ROUTE.search(line):
                            hits.append((path, n))
        # QA's own reports quote the done definition; they are not docs of
        # the product.
        hits = [h for h in hits if not h[0].startswith(
            (os.path.join("docs", "qa") + os.sep,
             os.path.join("tests", "qa") + os.sep))]
        changelog = [h for h in hits if h[0] == "CHANGELOG.md"
                     or h[0].startswith("changes" + os.sep)]
        rest = [h for h in hits if h not in changelog]
        # What is left on purpose: the design doc's history (9.1 "was"
        # column and "no legacy aliases", 9.2 the first plan) and the
        # product test that checks the old routes are 404.
        self.assertEqual(sorted({p for p, _ in rest}),
                         ["docs/plugins/design.md",
                          "tests/test_plugin_builtin.py"], rest)
        doc = read("docs", "plugins", "design.md").splitlines()
        for p, n in rest:
            if p == "docs/plugins/design.md":
                sec = [l for l in doc[:n] if l.startswith("### ")][-1]
                self.assertIn(sec, ("### 9.1 As done (`plugins-builtin`)",
                                    "### 9.2 The plan, as first written"))
        # The README's reference half (API table, docs list) moved to
        # README_AGENTS.md (readme-split-humans-agents); qa-s14-tidy.
        for p in ("pmtool/burnup.py", "pmtool/gitlinks.py",
                  "pmtool/server.py", "README.md", "README_AGENTS.md"):
            self.assertNotRegex(read(p), OLD_ROUTE)
        self.assertIn("/api/x/burnup", read("README_AGENTS.md"))
        readme = read("README_AGENTS.md")
        line = [l for l in readme.splitlines() if "docs/plugins/" in l
                and "authoring.md" in l]
        self.assertTrue(line, "README's docs/plugins/ line")
        self.assertNotIn("later, authoring.md", readme)


# ========================================================== logo-from-tokens

LOGOS = ("favicon.svg", "logo.svg", "logo-light.svg", "logo-dark.svg")


class LogoFromTokens(unittest.TestCase):
    """scripts/logo.py and tests/test_logo_from_tokens.py on a temp copy of
    the files they read (the repo's files are never written)."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s11-logo-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for rel in ("scripts/logo.py", "scripts/contrast_check.py",
                    "tests/test_logo_from_tokens.py",
                    "pmtool/static/app.css") + tuple(
                        "pmtool/static/" + n for n in LOGOS):
            dst = os.path.join(self.tmp, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, rel), dst)
        shutil.copytree(os.path.join(ROOT, "pmtool", "static", "css"),
                        os.path.join(self.tmp, "pmtool", "static", "css"))
        self.static = os.path.join(self.tmp, "pmtool", "static")
        self.env = child_env(self.tmp)

    def logo(self, *args):
        return subprocess.run([PY, os.path.join(self.tmp, "scripts",
                                                "logo.py"), *args],
                              capture_output=True, text=True, timeout=60,
                              cwd=self.tmp, env=self.env)

    def product_test(self):
        return subprocess.run([PY, os.path.join(
            self.tmp, "tests", "test_logo_from_tokens.py")],
            capture_output=True, text=True, timeout=120, cwd=self.tmp,
            env=self.env)

    def svg(self, name):
        with open(os.path.join(self.static, name), "rb") as f:
            return f.read()

    def test_repo_files_match_and_check_sh_runs_the_check(self):
        p = subprocess.run([PY, os.path.join(ROOT, "scripts", "logo.py"),
                            "--check"], capture_output=True, text=True,
                           timeout=60, cwd=ROOT, env=child_env(self.tmp))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("ok: 4 logo files match the tokens", p.stdout)
        self.assertIn("python3 scripts/logo.py --check",
                      read("scripts", "check.sh"))
        self.assertIn("run_step logo step_logo", read("scripts", "check.sh"))
        # The copy starts identical: the product test passes on it.
        p = self.product_test()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_test_fails_when_a_committed_file_differs(self):
        path = os.path.join(self.static, "logo-light.svg")
        with open(path, "ab") as f:
            f.write(b"<!-- hand edit -->\n")
        p = self.product_test()
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("test_committed_files_are_the_generated_ones",
                      p.stderr)
        self.assertIn("logo-light.svg differs from scripts/logo.py's output",
                      p.stderr)
        c = self.logo("--check")
        self.assertEqual(c.returncode, 1)
        self.assertIn("logo-light.svg: shapes or markup differ", c.stdout)

    def test_a_token_change_regenerates_the_four_files(self):
        css_path = os.path.join(self.static, "app.css")
        with open(css_path, encoding="utf-8") as f:
            css = f.read()
        m = re.search(r"--accent:\s*light-dark\(\s*(#[0-9a-fA-F]+)\s*,\s*"
                      r"(#[0-9a-fA-F]+)\s*\)", css)
        self.assertIsNotNone(m, "no --accent: light-dark(...) token")
        new = css[:m.start()] + "--accent: light-dark(#336699, #994433)" + \
            css[m.end():]
        with open(css_path, "w", encoding="utf-8") as f:
            f.write(new)
        before = {n: self.svg(n) for n in LOGOS}
        # The committed (copied) files now differ: the check and the
        # product test fail.
        c = self.logo("--check")
        self.assertEqual(c.returncode, 1, c.stdout)
        self.assertIn("tokens give", c.stdout)
        self.assertNotEqual(self.product_test().returncode, 0)
        # --write regenerates all four from the tokens.
        w = self.logo("--write")
        self.assertEqual(w.returncode, 0, w.stderr)
        for n in LOGOS:
            self.assertNotEqual(self.svg(n), before[n], n)
        self.assertIn(b"#369", self.svg("favicon.svg"))
        self.assertIn(b"#943", self.svg("logo.svg"))
        self.assertIn(b"#369", self.svg("logo-light.svg"))
        self.assertNotIn(b"#943", self.svg("logo-light.svg"))
        self.assertIn(b"#943", self.svg("logo-dark.svg"))
        self.assertEqual(self.logo("--check").returncode, 0)
        p = self.product_test()
        # test_check_fails_and_names_the_colours_when_a_token_changes
        # rewrites the light accent to #336699, which is now the token
        # itself, so that one test can't see a change on this copy; every
        # other test passes on the regenerated files.
        self.assertNotIn("test_committed_files_are_the_generated_ones",
                         p.stderr)
        self.assertNotIn("test_check_passes_on_the_repo", p.stderr)


# ======================= plugin-test-depends-on-test-order-touch-header-w (1)

class PluginTestOrder(unittest.TestCase):
    """test_board_settings, then test_plugin_builtin, in one process. Only
    the plugin tests' results count: test_board_settings has a Chrome test
    (TestKeyStaysSecretInBrowser) that can time out here with a temp HOME
    and other suites running; it is not part of this item."""

    def run_modules(self, *names):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s11-order-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = run_product_tests(tmp, ("-v",) + names)
        ran = re.findall(r"^(\w+) \(([\w.]+)\)\n?[^\n]*? \.\.\. (\w+)",
                         p.stderr, re.M)
        plugin = [(t, c, r) for t, c, r in ran
                  if c.startswith("test_plugin_builtin.")]
        board = [(t, c, r) for t, c, r in ran
                 if c.startswith("test_board_settings.")]
        bad = [x for x in plugin if x[2] not in ("ok", "skipped")]
        return plugin, board, bad, p

    def test_plugin_builtin_after_board_settings_in_one_process(self):
        plugin, board, bad, p = self.run_modules(
            "test_board_settings", "test_plugin_builtin.TestCliCost")
        self.assertGreater(len(board), 5, p.stderr[-3000:])
        self.assertIn("test_a_builtin_with_a_command_still_does",
                      [t for t, _, _ in plugin])
        self.assertEqual(bad, [], p.stderr[-4000:])

    def test_whole_modules_in_that_order(self):
        plugin, board, bad, p = self.run_modules("test_board_settings",
                                                 "test_plugin_builtin")
        self.assertGreater(len(plugin), 10, p.stderr[-3000:])
        self.assertEqual(bad, [], p.stderr[-4000:])


# ============================ docs-squads-spike-md-says-background-agents-keep

class DocsSquadsSpike(unittest.TestCase):
    def test_spike_notes_are_corrected(self):
        doc = read("docs", "squads-spike.md")
        self.assertIn("## What real runs showed (2026-11-26 to 27)", doc)
        tail = doc[doc.index("## What real runs showed"):]
        for needle in ("Nothing re-invoked it when a worker finished",
                       "The workers died with the lead", "**foreground**",
                       "never\n`run_in_background`", "ended_early"):
            self.assertIn(needle, tail)
        lines = doc.splitlines()
        claim = [i for i, l in enumerate(lines)
                 if "do keep the `-p`" in l][0]
        near = "\n".join(lines[claim:claim + 15])
        self.assertIn("**Corrected 2026-11-27:**", near)
        self.assertIn("#what-real-runs-showed-2026-11-26-to-27", near)
        first = [i for i, l in enumerate(lines)
                 if "can emit more than one `result`" in l][0]
        self.assertIn("**Corrected 2026-11-27:**",
                      "\n".join(lines[first:first + 10]))

    def test_no_doc_says_a_background_worker_wakes_the_lead(self):
        for rel in ("README.md", "docs/squad-live-dogfood.md",
                    "skills/pm/SKILL.md"):
            text = read(rel)
            self.assertNotRegex(text, r"(?i)background (worker|subagent)s?"
                                      r"[^.]{0,60}(wakes?|keeps?) the lead",
                                rel)


# ============== more-activity-feed-noise-and-the-inbox-wording-d (feed/API)

def run_feed(events):
    from tests.test_board_leftovers_4 import run_feed as rf
    return {r[0]: (r[1], r[2]) for r in rf(events)}


@unittest.skipUnless(NODE, "node is not installed")
class FeedNoiseAndInboxWording(S10Case, ServerMixin, FakeAssistantMixin):
    """Real events from a temp DB through the board's own feed.js /
    feed-rows.js (node, the product test's runner), compared with what the
    Inbox API says."""

    def events(self):
        return self.api("GET", "/api/events?project=demo&limit=500")["events"]

    def titled(self, evs):
        tasks = {t["id"]: t["title"] for t in self.api(
            "GET", "/api/tasks?project=demo")["tasks"]}
        for e in evs:
            e["title"] = tasks.get(e.get("task_id"))
        return evs

    def test_triage_accept_and_duplicate_are_one_row_each(self):
        self.init_project()
        self.pm("task", "add", "orig", "Original")
        a = self.j("triage", "add", "Login breaks", "--detail", "Steps.",
                   "--source", "worker")
        a = (a.get("item") or a)["id"]
        self.pm("triage", "accept", str(a), "--slug", "login-breaks")
        b = self.j("triage", "add", "Same as orig", "--detail", "Again.",
                   "--source", "worker")
        b = (b.get("item") or b)["id"]
        self.pm("triage", "duplicate", str(b), "orig")
        self.serve()
        evs = self.events()
        feed = run_feed(evs)
        rows = [e for e in evs if feed[e["id"]][0]]
        kinds = [e["kind"] for e in rows]
        self.assertEqual(kinds.count("triage_accept"), 1, kinds)
        self.assertEqual(kinds.count("triage_duplicate"), 1, kinds)
        acc_add = [e for e in evs if e["kind"] == "task_add"
                   and e["task_id"] == "demo--login-breaks"]
        self.assertEqual(len(acc_add), 1)
        self.assertEqual(acc_add[0]["data"].get("via"), "triage_accept")
        self.assertFalse(feed[acc_add[0]["id"]][0])
        dup_c = [e for e in evs if e["kind"] == "comment_add"
                 and e["task_id"] == "demo--orig"]
        self.assertEqual(len(dup_c), 1)
        self.assertFalse(feed[dup_c[0]["id"]][0])
        # A plain task_add and a plain comment still get their row.
        plain = [e for e in evs if e["kind"] == "task_add"
                 and e["task_id"] == "demo--orig"][0]
        self.assertTrue(feed[plain["id"]][0])
        self.pm("comment", "add", "orig", "A real comment", "--author", "pm")
        evs = self.events()
        c = [e for e in evs if e["kind"] == "comment_add"
             and "via" not in e["data"]][0]
        self.assertTrue(run_feed([c])[c["id"]][0])

    def test_push_rows_only_when_it_failed_and_no_gc_rows(self):
        origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", origin], check=True,
                       env=self.env)
        self.git(self.repo, "remote", "add", "origin", origin)
        self.git(self.repo, "push", "-q", "origin", "main")
        self.init_project()
        self.pm("project", "set", "--auto-push")
        self.task_branch("a")
        d = self.j("merge", "a", "--no-serve")
        self.assertTrue(d["push"]["pushed"], d)
        self.git(self.repo, "remote", "set-url", "origin",
                 os.path.join(self.tmp, "gone.git"))
        self.task_branch("b")
        d = self.j("merge", "b", "--no-serve")
        self.assertFalse(d["push"]["pushed"], d)
        self.pm("gc", "--apply")
        self.serve()
        evs = self.events()
        kinds = {e["kind"] for e in evs}
        self.assertTrue({"push", "push_failed", "gc", "merge"} <= kinds,
                        kinds)
        feed = run_feed(evs)
        shown = [e["kind"] for e in evs if feed[e["id"]][0]]
        self.assertNotIn("push", shown)
        self.assertNotIn("gc", shown)
        self.assertEqual(shown.count("push_failed"), 1, shown)
        self.assertEqual(shown.count("merge"), 2, shown)
        # pm log keeps them.
        log = [e["kind"] for e in self.j("log", "--limit", "200")["events"]]
        self.assertIn("push", log)
        self.assertIn("gc", log)

    def test_inbox_says_events_in_the_feeds_words(self):
        self.init_project()
        self.use_fake_assistant()
        self.pm("sprint", "add", "Sprint 1")
        self.pm("sprint", "add", "Sprint 2")
        self.pm("task", "add", "r1", "Review me", "--sprint", "Sprint 1")
        self.pm("task", "move", "r1", "review", "--owner", "you")
        self.pm("task", "add", "y1", "Hand over", "--sprint", "Sprint 1")
        self.pm("task", "update", "y1", "--owner", "you", "--priority", "P0")
        self.pm("task", "add", "f1", "Fails")
        self.pm("run", "start", "f1")
        self.pm("run", "finish", "f1", "--outcome", "failed", "--verdict",
                "tests broke")
        self.pm("task", "add", "qb", "A QA bug", "--label", "qa", "--label",
                "bug")
        self.task_branch("m1")
        self.pm("merge", "m1", "--no-push", "--no-serve")
        rid = self.j("request", "add", "Rename the Done lane")["request"]["id"]
        self.settle(rid)
        self.pm("request", "reply", str(rid), "Planned it.")
        r2 = self.j("request", "add", "Why slow?", "--no-assistant")[
            "request"]["id"]
        self.j("request", "result", str(r2), "--data", json.dumps(
            {"understood": "u", "answer": "It reads every row."}))
        self.pm("request", "close", str(r2), "--status", "answered")
        self.serve()
        inbox = self.api("GET", "/api/inbox?project=demo&limit=500")
        evs = self.titled(self.events())
        by_id = {e["id"]: e for e in evs}
        feed = run_feed(evs)
        compared = []
        for item in inbox["items"]:
            for ie in item["events"]:
                e = by_id.get(ie["id"])
                if e is None or e["kind"] == "sprint_close":
                    continue
                compared.append(e["kind"])
                self.assertEqual(ie["summary"], feed[ie["id"]][1],
                                 (item["key"], e["kind"], e["data"]))
        kinds = set(compared)
        for k in ("status", "update", "run_finish", "task_add",
                  "request_update", "request_message"):
            self.assertIn(k, kinds)
        # The request sentences of the Inbox are the feed's.
        req = [e for e in evs if e["kind"] == "request_update"]
        from pmtool import inbox_feed
        for e in req:
            want = feed[e["id"]][1] if feed[e["id"]][0] else None
            got = inbox_feed.request_update_text(e["data"])
            if got is not None or want is not None:
                self.assertEqual(got, want, e["data"])

    # Found by qa-s11-cli: feed.js changeList() words a sprint change as
    # "Sprint 1 → Sprint 2" (names that already say "sprint"), the Inbox's
    # Python copy (inbox_feed.change_list) as "sprint Sprint 1 → Sprint 2".
    # qa-bug-inbox-sprint-change-wording (P2): was an expectedFailure, fixed
    # in 12df0f7 (qa-fixes-s11-a, 50a0db3); marker removed by qa-s11-report.
    def test_a_sprint_change_reads_the_same_in_the_inbox(self):
        self.init_project()
        self.pm("sprint", "add", "Sprint 1")
        self.pm("sprint", "add", "Sprint 2")
        self.pm("task", "add", "y1", "Hand over", "--sprint", "Sprint 1")
        self.pm("task", "update", "y1", "--owner", "you", "--sprint",
                "Sprint 2")
        self.serve()
        inbox = self.api("GET", "/api/inbox?project=demo")
        item = [i for i in inbox["items"] if i["key"] == "task:y1"][0]
        evs = self.titled(self.events())
        upd = [e for e in evs if e["kind"] == "update"
               and e["task_id"] == "demo--y1"][-1]
        feed = run_feed([upd])[upd["id"]][1]
        self.assertIn("Sprint 1 → Sprint 2", feed)
        self.assertEqual(item["summary"], feed)


# ================= leftovers-from-the-first-qa-fix-batch (items 2 and 4)

class LeftoversFirstQaFixBatch(S10Case, ServerMixin):
    def test_sprint_add_says_sprint_once(self):
        self.init_project()
        out = self.pm("sprint", "add", "Sprint 9")
        self.assertEqual(out.strip(), "added Sprint 9 (planned)")
        self.assertEqual(self.pm("sprint", "add", "S2").strip(),
                         "added sprint S2 (planned)")
        self.assertNotIn("sprint Sprint", self.pm("sprint", "add",
                                                  "sprint 10"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_reopened_duplicate_counts_the_same_in_strip_and_burnup(self):
        self.init_project()
        self.pm("sprint", "add", "S1")
        self.pm("sprint", "start", "S1")
        for slug in ("a", "b", "c", "d"):
            self.pm("task", "add", slug, slug.upper(), "--sprint", "S1")
        self.pm("task", "move", "a", "done")
        self.pm("task", "relate", "b", "duplicate", "a")   # done duplicate
        self.pm("task", "relate", "c", "duplicate", "a")
        self.pm("task", "move", "c", "backlog")            # reopened
        self.assertEqual(self.j("task", "show", "c")["duplicate_of"], "a")
        self.serve()
        tasks = self.api("GET", "/api/tasks?project=demo")["tasks"]
        strip = self.count_tasks([t for t in tasks if t["sprint"] == "S1"])
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual((strip["total"], strip["done"]), (3, 1), strip)
        self.assertEqual((burn["totals"]["scope"],
                          burn["totals"]["completed"]),
                         (strip["total"], strip["done"]), burn["totals"])
        # Done again as a duplicate: out of both.
        self.pm("task", "move", "c", "done")
        tasks = self.api("GET", "/api/tasks?project=demo")["tasks"]
        strip = self.count_tasks([t for t in tasks if t["sprint"] == "S1"])
        burn = self.api("GET", "/api/x/burnup?project=demo&sprint=S1")
        self.assertEqual((strip["total"], burn["totals"]["scope"]), (2, 2))

    def count_tasks(self, tasks):
        tmp = os.path.join(self.tmp, "node")
        os.makedirs(tmp, exist_ok=True)
        js = read("pmtool", "static", "sprint.js")
        js = js.replace('"/core.js"', '"./core.js"').replace(
            '"/runs.js"', '"./runs.js"')
        files = {
            "sprint.js": js, "package.json": '{"type": "module"}',
            "core.js": 'export var $ = null, ALL = "*", NO_SPRINT = "none", '
                       'SPRINT_PREFIX = "s:", state = {}, ui = {}, el = null;'
                       '\nexport var LANES = [];\nexport function feature() {}'
                       '\n',
            "runs.js": "export function duration() {}\n"
                       "export function statsPayload() {}\n",
            "run.mjs": 'const { countTasks } = await import("./sprint.js");\n'
                       'const t = JSON.parse(process.argv[2]);\n'
                       'console.log(JSON.stringify(countTasks(t)));\n'}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w") as f:
                f.write(text)
        p = subprocess.run([NODE, os.path.join(tmp, "run.mjs"),
                            json.dumps(tasks)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)


# ======================================== inbox-follow-ups (API, item 1)

class InboxFollowUps(S10Case, ServerMixin):
    def test_a_qa_bug_parent_is_not_a_qa_bug_filed(self):
        self.init_project()
        self.pm("task", "add", "qa-fixes", "QA fixes", "--label", "qa",
                "--label", "bug")
        self.pm("task", "add", "qa-bug-one", "Bug one", "--label", "qa",
                "--label", "bug", "--parent", "qa-fixes")
        self.pm("task", "add", "qa-bug-two", "Bug two", "--label", "qa",
                "--label", "bug")
        self.serve()
        d = self.api("GET", "/api/inbox?project=demo")
        bugs = sorted(i["task"] for i in d["items"] if i["kind"] == "qa_bug")
        self.assertEqual(bugs, ["qa-bug-one", "qa-bug-two"])
        for i in d["items"]:
            if i["task"] == "qa-fixes":
                self.assertNotIn("QA bug filed", i["title"])
        cli = self.j("inbox")
        self.assertEqual(sorted(i["task"] for i in cli["items"]
                                if i["kind"] == "qa_bug"), bugs)
        self.assertNotIn("QA bug filed: QA fixes", self.pm("inbox"))
        # A sub-task added later turns a filed leaf bug into a parent.
        self.pm("task", "add", "qa-bug-three", "Bug three", "--label", "qa",
                "--label", "bug", "--parent", "qa-bug-two")
        d = self.api("GET", "/api/inbox?project=demo")
        self.assertEqual(sorted(i["task"] for i in d["items"]
                                if i["kind"] == "qa_bug"),
                         ["qa-bug-one", "qa-bug-three"])


# ======================================== flaky-merge-lock-wait

class FlakyMergeLockWait(unittest.TestCase):
    def test_the_wait_test_passes_ten_times_in_a_row(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s11-lock-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        name = ("test_merge_lock.SameTargetTest."
                "test_wait_gives_up_then_waits_for_release")
        p = run_product_tests(tmp, [name] * 10)
        self.assertEqual(p.returncode, 0, p.stderr[-4000:])
        self.assertIn("Ran 10 tests", p.stderr)

    def test_the_holder_waits_on_the_condition_not_a_delay(self):
        src = read("tests", "test_merge_lock.py")
        body = src[src.index("def test_wait_gives_up_then_waits_for_release"):
                   src.index("class IntegrateLockTest")]
        self.assertIn("waiting.wait(", body)
        self.assertIn("mock.patch.object(merge_train, \"_say\"", body)
        self.assertNotRegex(body, r"time\.sleep\(")


# ====================== re-test: qa-bug-inbox-limit-not-validated (Sprint 10)

class InboxLimitRetest(S10Case, ServerMixin):
    def test_limit_below_one_is_refused_both_ways(self):
        self.init_project()
        self.pm("task", "add", "r1", "R1")
        self.pm("task", "move", "r1", "review", "--owner", "you")
        for v in ("0", "-1"):
            err = self.fails("inbox", "--limit", v)
            self.assertIn("--limit must be at least 1", err)
        self.assertEqual(len(self.j("inbox", "--limit", "1")["items"]), 1)
        self.serve()
        # The API refuses it too (it clamped to 1 when the bug was filed).
        for v in ("0", "-1"):
            code, raw = self.http("GET", "/api/inbox?project=demo&limit=" + v)
            self.assertEqual(code, 400, raw)
            self.assertIn(b"limit must be >= 1", raw)

    def test_no_contradicting_nothing_waiting_line(self):
        self.init_project()
        self.pm("task", "add", "r1", "R1")
        self.pm("task", "move", "r1", "review", "--owner", "you")
        self.pm("inbox", "read", "task:r1")
        out = self.pm("inbox", "--unread")
        self.assertIn("1 waiting on you", out)
        self.assertNotIn("Nothing is waiting on you.", out)


# ====================== re-test: qa-bug-serial-tests-run-qa-suite (Sprint 9)

PLAN_CODE = r'''
import importlib.util, json, sys, unittest
spec = importlib.util.spec_from_file_location("run_tests", sys.argv[1])
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)
seen = {}
def fake_run_unit(names, verbosity, base_tmp, label, live=False, machine=None):
    seen.setdefault(MODE, []).append(list(names))
    return label, {"run": 0, "failures": [], "errors": [], "unexpected": [],
                   "skipped": 0, "times": {}, "seconds": 0, "wall": 0}, ""
rt.run_unit = fake_run_unit
rt.report = lambda *a, **k: 0
rt.save_times = lambda *a, **k: None
for MODE, argv in (("serial", ["--serial"]), ("serial_qa", ["--serial", "--qa"]),
                   ("parallel", ["-j", "4"]), ("parallel_qa", ["-j", "4", "--qa"])):
    rt.main(argv)
ids = []
def walk(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            walk(t)
        else:
            ids.append(t.id())
rt.setup_path()
walk(unittest.TestLoader().loadTestsFromNames(seen["serial"][0]))
print(json.dumps({"plans": seen, "serial_ids": ids}))
'''


class SerialPlanRetest(unittest.TestCase):
    """scripts/run_tests.py's plans, read with run_unit stubbed (no test
    runs): --serial and the parallel default cover the same modules;
    --qa adds tests/qa in both."""

    @classmethod
    def setUpClass(cls):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="qa-s11-plan-"))
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        # The plans without Chrome, as run_product_tests: with
        # PM_BROWSER_TESTS=1 (run_modules.py --browser) the product module
        # tests/test_board_scroll_bottom.py takes QA's Chrome class in on
        # purpose (afdbeb1), so the serial suite would hold tests.qa ids
        # (qa-s19-tidy).
        env = child_env(tmp)
        env.pop("PM_BROWSER_TESTS", None)
        p = subprocess.run([PY, "-c", PLAN_CODE,
                            os.path.join(ROOT, "scripts", "run_tests.py")],
                           cwd=ROOT, env=env, capture_output=True,
                           text=True, timeout=600)
        if p.returncode:
            raise AssertionError(p.stderr[-3000:])
        cls.data = json.loads(p.stdout.strip().splitlines()[-1])

    @staticmethod
    def modules(units):
        out = set()
        for names in units:
            for n in names:
                parts = n.split(".")
                out.add(".".join(parts[:3]) if n.startswith("tests.qa.")
                        else parts[0])
        return out

    def no_test_modules(self):
        """Modules the serial plan names that hold no test (helpers named
        test*.py, e.g. testcase_shadow.py): the parallel plan lists test
        classes, so it can't name them; they add nothing to either run."""
        serial = self.modules(self.data["plans"]["serial"])
        with_tests = {i.split(".")[0] for i in self.data["serial_ids"]}
        return serial - with_tests

    def test_serial_and_parallel_cover_the_same_modules(self):
        plans = self.data["plans"]
        self.assertEqual(len(plans["serial"]), 1)  # one process
        serial = self.modules(plans["serial"])
        parallel = self.modules(plans["parallel"])
        self.assertEqual(serial - self.no_test_modules(), parallel)
        self.assertLessEqual(len(self.no_test_modules()), 5)
        self.assertFalse([m for m in serial if "qa" in m.split(".")[:2]])
        self.assertGreater(len(serial), 100)

    def test_serial_suite_has_no_qa_tests(self):
        ids = self.data["serial_ids"]
        self.assertGreater(len(ids), 500)
        self.assertEqual([i for i in ids if i.startswith(("qa.", "tests.qa."))],
                         [])

    def test_qa_flag_adds_the_qa_suites_in_both_modes(self):
        plans = self.data["plans"]
        qa = {"tests.qa." + n[:-3] for n in os.listdir(
            os.path.join(ROOT, "tests", "qa"))
            if n.startswith("test") and n.endswith(".py")}
        for mode in ("serial_qa", "parallel_qa"):
            mods = self.modules(plans[mode])
            self.assertTrue(qa <= mods, (mode, qa - mods))
        self.assertEqual(self.modules(plans["serial_qa"])
                         - self.no_test_modules(),
                         self.modules(plans["parallel_qa"]))
        check = read("scripts", "check.sh")
        self.assertIn('CHECK_QA:-0}" == "1" ]]; then args+=(--qa)', check)
        self.assertIn('CHECK_SERIAL:-0}" == "1" ]]; then args+=(--serial)',
                      check)


if __name__ == "__main__":
    unittest.main()
