"""Task templates (pmtool/task_templates.py): parsing, validation and
precedence, ``pm template``, ``pm task add --template``, ``pm task lint``,
``GET /api/templates`` / ``POST /api/tasks`` with ``template``, and the
board's wiring (task-templates.js, create.js, triage-forms.js)."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import db, task_templates as tt
from tests import board_files
from tests.repo_template import init_repo
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

NODE = shutil.which("node")
BUILTINS = ("board-feature", "bug", "chore", "feature", "follow-up", "spike")

GOOD = """---
description: A custom bug report.
title_prefix: Bug:
priority: P0
owner: you
labels: Bug, customer
---
## What happens

[[What you see]]

## Done when

- [[A check]]
"""


def write(d, name, text):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + ".md"), "w", encoding="utf-8") as f:
        f.write(text)


class TestParse(unittest.TestCase):
    def test_good_template(self):
        t = tt.parse(GOOD, "my-bug", "user", "/x/my-bug.md")
        self.assertEqual((t["name"], t["origin"], t["title_prefix"],
                          t["priority"], t["owner"], t["labels"]),
                         ("my-bug", "user", "Bug:", "P0", "you",
                          ["bug", "customer"]))
        self.assertEqual(t["headings"], ["What happens", "Done when"])
        self.assertEqual(tt.blanks(t["body"]), ["[[What you see]]",
                                                "[[A check]]"])
        self.assertTrue(t["body"].startswith("## What happens"))

    def test_optional_keys_and_comments(self):
        t = tt.parse("---\n# a comment\n\ndescription: d\n---\n"
                     "Done when it works.\n", "x")
        self.assertEqual((t["title_prefix"], t["priority"], t["owner"],
                          t["labels"]), ("", None, None, []))

    def test_errors_name_the_problem(self):
        cases = [
            ("no front matter", "## Done when\nx\n", "start with a '---'"),
            ("unclosed", "---\ndescription: d\n", "no closing '---'"),
            ("not key value", "---\ndescription d\n---\nDone when x\n",
             "expected 'key: value'"),
            # (size is a key since task-model-routing)
            ("unknown key", "---\ndescription: d\ncolour: L\n---\nDone when x",
             "unknown key 'colour'"),
            ("bad size", "---\ndescription: d\nsize: XL\n---\nDone when x",
             "invalid size"),
            ("twice", "---\ndescription: d\ndescription: e\n---\nDone when x",
             "given twice"),
            ("no description", "---\npriority: P1\n---\nDone when x",
             "'description' is required"),
            ("bad priority", "---\ndescription: d\npriority: P9\n---\n"
             "Done when x", "priority must be one of P0, P1, P2"),
            ("bad owner", "---\ndescription: d\nowner: bob\n---\nDone when x",
             "owner must be one of"),
            ("bad label", "---\ndescription: d\nlabels: ok, !!\n---\n"
             "Done when x", "labels:"),
            ("empty body", "---\ndescription: d\n---\n\n", "body"),
            ("no done", "---\ndescription: d\n---\n## What\n[[x]]\n",
             "done definition"),
        ]
        for what, text, msg in cases:
            with self.subTest(what):
                with self.assertRaises(tt.TemplateError) as cm:
                    tt.parse(text, "t", path="/p/t.md")
                self.assertIn(msg, str(cm.exception))
                self.assertTrue(str(cm.exception).startswith("/p/t.md"))
        with self.assertRaisesRegex(tt.TemplateError, "file name"):
            tt.parse(GOOD, "Bad Name")

    def test_builtins_are_valid_and_have_blanks_and_done_when(self):
        templates, warnings = tt.load_all(None)
        self.assertEqual(warnings, [])
        builtin = {n for n, t in templates.items() if t["origin"] == "built-in"}
        self.assertTrue(set(BUILTINS) <= builtin, builtin)
        for name in BUILTINS:
            with self.subTest(name):
                t = templates[name]
                self.assertIn("Done when", t["headings"])
                self.assertTrue(tt.blanks(t["body"]))
                self.assertTrue(t["description"].endswith("."))
                # A fresh skeleton fails lint until it is filled in.
                self.assertTrue(tt.lint(t["body"]))
        bug = templates["bug"]["body"]
        for h in ("What happens", "What should happen", "Steps to reproduce",
                  "Where"):
            self.assertIn("## " + h, bug)
        self.assertIn("A test reproduces the bug", bug)
        spike = templates["spike"]
        self.assertEqual(spike["title_prefix"], "Spike:")
        self.assertIn("No product code", spike["body"])
        self.assertIn("recommendation", spike["body"])
        bf = templates["board-feature"]["body"]
        for h in ("Behaviour", "Entry points", "Keyboard", "Accessibility"):
            self.assertIn("## " + h, bf)
        self.assertIn("390, 1024 and 1440", bf)


class TestPrecedence(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = mock.patch.dict(os.environ, {
            "PM_HOME": os.path.join(self.tmp, "home"),
            "PM_DB": os.path.join(self.tmp, "home", "pm.db"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.repo = init_repo(os.path.join(self.tmp, "repo"))
        self.user = os.path.join(self.tmp, "home", "templates", "tasks")
        self.proj = os.path.join(self.repo, ".pm", "templates", "tasks")

    def test_project_beats_user_beats_builtin(self):
        write(self.user, "bug", GOOD.replace("A custom", "User's"))
        write(self.user, "mine", GOOD)
        write(self.proj, "bug", GOOD.replace("A custom", "Project's"))
        templates, warnings = tt.load_all(self.repo)
        self.assertEqual(warnings, [])
        self.assertEqual(templates["bug"]["origin"], "project")
        self.assertEqual(templates["bug"]["overrides"], "user")
        self.assertTrue(templates["bug"]["description"].startswith("Project"))
        self.assertEqual(templates["mine"]["origin"], "user")
        self.assertEqual(templates["spike"]["origin"], "built-in")
        # Outside the repo, only the user's.
        self.assertEqual(tt.load_all(self.tmp)[0]["bug"]["origin"], "user")
        sub = os.path.join(self.repo, "a", "b")
        os.makedirs(sub)
        self.assertEqual(tt.load_all(sub)[0]["bug"]["origin"], "project")

    def test_a_broken_file_is_skipped_with_a_warning(self):
        write(self.user, "bug", "no front matter\n")
        write(self.user, "Bad_Name", GOOD)
        templates, warnings = tt.load_all(None)
        self.assertEqual(templates["bug"]["origin"], "built-in")
        self.assertNotIn("Bad_Name", templates)
        self.assertEqual(len(warnings), 2, warnings)
        self.assertTrue(all(w.startswith("skipped " + self.user)
                            for w in warnings))
        with self.assertRaisesRegex(KeyError, "no template 'nope'"):
            tt.get("nope")


class TestApplyAndLint(unittest.TestCase):
    def setUp(self):
        self.t = tt.parse(GOOD, "my-bug")

    def test_defaults_and_overrides(self):
        f = tt.apply(self.t, "Login  fails")
        self.assertEqual((f["title"], f["priority"], f["owner"], f["labels"]),
                         ("Bug: Login fails", "P0", "you",
                          ["bug", "customer"]))
        self.assertEqual(f["detail"], self.t["body"].strip())
        f = tt.apply(self.t, "bug: already", priority="P2", owner="pm",
                     labels=["from-user"])
        self.assertEqual((f["title"], f["priority"], f["owner"], f["labels"]),
                         ("bug: already", "P2", "pm",
                          ["bug", "customer", "from-user"]))
        plain = tt.parse("---\ndescription: d\n---\nDone when x.\n", "p")
        f = tt.apply(plain, "T")
        self.assertEqual((f["title"], f["priority"], f["owner"], f["labels"]),
                         ("T", "P1", "pm", []))

    def test_detail_fills_the_first_blank_section(self):
        f = tt.apply(self.t, "x", detail="It crashes on save.")
        self.assertEqual(f["detail"], "## What happens\n\nIt crashes on save."
                         "\n\n## Done when\n\n- [[A check]]")
        # Written from the skeleton: kept as it is.
        mine = "## What happens\n\nBoom.\n\n## Done when\n\nNo boom."
        self.assertEqual(tt.apply(self.t, "x", detail=mine)["detail"], mine)
        # No headings: the first blank; no blank: in front.
        self.assertEqual(tt.fill_first_blank("Do [[a]] and [[b]].", "X"),
                         "Do X and [[b]].")
        self.assertEqual(tt.fill_first_blank("Body.\n", "X"), "X\n\nBody.\n")

    def test_lint(self):
        self.assertEqual(tt.lint("Add it. Done when `make test` passes."), [])
        self.assertEqual(tt.lint("## Done when\n\n- The page shows it.\n"), [])
        self.assertEqual(tt.lint("## Acceptance criteria\n- ok"), [])
        self.assertEqual(tt.lint("Done when:\n- the test passes\n"), [])
        self.assertIn("no done definition", tt.lint("Make it better.")[0])
        self.assertIn("no done definition", tt.lint("")[0])
        self.assertIn("is empty", tt.lint("## Done when\n\n## Notes\nx")[0])
        p = tt.lint("## Done when\n[[a]] [[b]] [[c]]")
        self.assertEqual(p, ["3 unfilled template blanks: [[a]], [[b]] and 1 "
                             "more"])
        # A shell test is not a blank.
        self.assertEqual(tt.lint("Run `[[ -f x ]]`. Done when it passes."), [])


class TestCLI(CLITestCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"PM_HOME": os.path.join(self.tmp,
                                                                 "home")})
        p.start()
        self.addCleanup(p.stop)
        self.user = os.path.join(self.tmp, "home", "templates", "tasks")

    def test_template_list_show_path(self):
        write(self.user, "broken", "nope\n")
        out = self.j("template", "list")
        names = [t["name"] for t in out["templates"]]
        self.assertTrue(set(BUILTINS) <= set(names))
        self.assertEqual(names, sorted(names))
        row = [t for t in out["templates"] if t["name"] == "bug"][0]
        self.assertEqual(set(row) - {"overrides"},
                         {"name", "origin", "description", "title_prefix",
                          "priority", "owner", "labels", "path"})
        self.assertEqual(len(out["warnings"]), 1)
        text = self.ok("template", "list")
        self.assertRegex(text, r"(?m)^bug +built-in +Something is broken")
        self.assertIn("warning: skipped ", text)
        show = self.j("template", "show", "spike")
        self.assertIn("## Done when", show["body"])
        self.assertEqual(show["title_prefix"], "Spike:")
        self.assertIn("title prefix: Spike:", self.ok("template", "show",
                                                      "spike"))
        path = self.j("template", "path")
        self.assertEqual(path["user"], self.user)
        self.assertIsNone(path["project"])  # cwd isn't a repo
        self.assertIn("cp ", self.ok("template", "path"))
        _, err = self.pm_fail("template", "show", "nope")
        self.assertIn("no template 'nope'", err)

    def test_task_add_with_template(self):
        t = self.j("-p", "demo", "task", "add", "crash", "Login crashes",
                   "--template", "bug", "--detail", "500 on empty password",
                   "--label", "from-user", "--owner", "you")
        self.assertEqual((t["title"], t["priority"], t["owner"], t["labels"]),
                         ("Login crashes", "P1", "you", ["bug", "from-user"]))
        self.assertTrue(t["detail"].startswith(
            "## What happens\n\n500 on empty password\n\n## What should"))
        t = self.j("-p", "demo", "task", "add", "att", "Attachments",
                   "--template", "spike")
        self.assertEqual((t["title"], t["priority"]),
                         ("Spike: Attachments", "P2"))
        self.assertEqual(t["detail"], tt.get("spike")["body"].strip())
        # No template: the old defaults.
        t = self.j("-p", "demo", "task", "add", "plain", "Plain")
        self.assertEqual((t["priority"], t["owner"], t["detail"]),
                         ("P1", "pm", ""))
        self.pm_fail("-p", "demo", "task", "add", "x", "X", "--template",
                     "nope")

    def test_task_lint(self):
        self.ok("-p", "demo", "task", "add", "good", "Good", "--detail",
                "Add it. Done when the test passes.")
        self.ok("-p", "demo", "task", "add", "vague", "Vague", "--detail",
                "Make it nicer.")
        self.ok("-p", "demo", "task", "add", "tpl", "Tpl", "--template", "bug")
        self.ok("-p", "demo", "task", "add", "fin", "Fin", "--detail", "x")
        self.ok("-p", "demo", "task", "move", "fin", "done")
        self.assertEqual(self.run_pm("-p", "demo", "task", "lint",
                                     "good")[0], 0)
        rc, out, _ = self.run_pm("-p", "demo", "--json", "task", "lint",
                                 "--all-open")
        self.assertEqual(rc, 1)
        d = json.loads(out)
        self.assertFalse(d["ok"])
        by = {r["slug"]: r["problems"] for r in d["tasks"]}
        self.assertEqual(set(by), {"good", "vague", "tpl"})  # not done ones
        self.assertEqual(by["good"], [])
        self.assertIn("no done definition", by["vague"][0])
        self.assertIn("unfilled template blanks", by["tpl"][0])
        rc, out, _ = self.run_pm("-p", "demo", "task", "lint", "vague")
        self.assertEqual(rc, 1)
        self.assertIn("vague: no done definition", out)
        self.pm_fail("-p", "demo", "task", "lint")
        self.pm_fail("-p", "demo", "task", "lint", "nope")


class TestAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        p = mock.patch.dict(os.environ, {
            "PM_HOME": os.path.join(tmp, "home"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        p.start()
        self.addCleanup(p.stop)
        repo = init_repo(os.path.join(tmp, "alpha"))
        subprocess.run(["git", "-C", repo, "config", "pm.project", "alpha"],
                       check=True)
        write(os.path.join(repo, ".pm", "templates", "tasks"), "ours", GOOD)
        self.srv.repo_hint = repo

    def post(self, body, status=201):
        resp, data = self.request("POST", "/api/tasks", body=body)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def test_list_with_bodies_and_project_templates(self):
        d = self.get("/api/templates?project=alpha")
        by = {t["name"]: t for t in d["templates"]}
        self.assertTrue(set(BUILTINS) <= set(by))
        self.assertEqual(by["ours"]["origin"], "project")
        self.assertIn("## Done when", by["bug"]["body"])
        self.assertIn("Done when", by["bug"]["headings"])
        self.assertTrue(by["bug"]["blanks"])
        self.assertNotIn("ours", [t["name"] for t in
                                  self.get("/api/templates")["templates"]])

    def test_create_with_template(self):
        t = self.post({"project": "alpha", "title": "Save fails",
                       "template": "ours"})
        self.assertEqual((t["slug"], t["title"], t["priority"], t["owner"],
                          t["labels"]),
                         ("save-fails", "Bug: Save fails", "P0", "you",
                          ["bug", "customer"]))
        self.assertTrue(t["detail"].startswith("## What happens"))
        # The board sends the edited skeleton and its own priority/owner.
        t = self.post({"project": "alpha", "title": "Crash", "slug": "crash",
                       "template": "bug", "priority": "P0", "owner": "pm",
                       "detail": "## What happens\n\nBoom\n\n## Done when\n\nok"})
        self.assertEqual((t["priority"], t["detail"], t["labels"]),
                         ("P0", "## What happens\n\nBoom\n\n## Done when\n\nok",
                          ["bug"]))
        resp, data = self.request("POST", "/api/tasks", body={
            "project": "alpha", "title": "X", "template": "nope"})
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(data)["field"], "template")


class TestBoardWiring(unittest.TestCase):
    def setUp(self):
        self.js = board_files.read("task-templates.js")

    def test_registered_once_with_hooks(self):
        name, order, call = board_files.features()["task-templates"]
        self.assertEqual((name, order), ("task-templates.js", 350))
        for hook in ("createFields", "createPristine", "templatePicker"):
            self.assertIn(hook, call)
        self.assertLessEqual(self.js.count("\n"), 400)
        self.assertIn('"/api/templates?project="', self.js)

    def test_create_and_triage_call_the_hooks(self):
        create = board_files.read("create.js")
        self.assertIn("if (ui.createFields) Object.assign(b, ui.createFields());",
                      create)
        self.assertIn("ui.createPristine && ui.createPristine()", create)
        triage = board_files.read("triage-forms.js")
        self.assertIn("ui.templatePicker({ project: it.project", triage)

    def test_ui_text_and_stylesheet(self):
        for text in ('"Template"', '"No template"', '"Use template"',
                     '"Keep my detail"', "Detail already has text."):
            self.assertIn(text, self.js)
        css = board_files.css()
        self.assertIn(".template-ask", css)
        mine = board_files.read("css/350-task-templates.css")
        self.assertNotRegex(mine, r"#[0-9a-fA-F]{3,8}\b")  # tokens only

    @unittest.skipUnless(NODE, "node is not installed")
    def test_js_fill_matches_python(self):
        m = re.search(r"var BLANK = .*?\nvar HEADING = .*?\n", self.js, re.S)
        f = re.search(r"export function fillFirstBlank\(body, text\) \{.*?\n\}",
                      self.js, re.S)
        bodies = [tt.get(n)["body"] for n in BUILTINS] + [
            "Do [[a]] and [[b]].", "Body.\n", "## A\nx\n## B\n[[y]]\n"]
        samples = [[b, t] for b in bodies for t in ("Mine.", "  two\nlines ",
                                                    "")]
        src = m.group(0) + f.group(0).replace("export ", "") + (
            "\nprocess.stdout.write(JSON.stringify(%s.map(function (s) "
            "{ return fillFirstBlank(s[0], s[1]); })));" % json.dumps(samples))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "fill.js")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(src)
            out = subprocess.run([NODE, path], capture_output=True, text=True,
                                 timeout=30, check=True).stdout
        self.assertEqual(json.loads(out),
                         [tt.fill_first_blank(b, t) for b, t in samples])


class TestDocs(unittest.TestCase):
    def read(self, *p):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *p), encoding="utf-8") as f:
            return f.read()

    def test_prompt_and_skill_mention_templates_and_lint(self):
        prompt = self.read("pmtool", "templates", "assistant_prompt.md")
        self.assertIn("template list", prompt)
        self.assertIn("--template NAME", prompt)
        skill = self.read("skills", "pm", "SKILL.md")
        self.assertIn("--template <name>", skill)
        self.assertIn("pm task lint <slug>", skill)


if __name__ == "__main__":
    unittest.main()
