"""A squad's type (pmtool/squad_type_use.py): ``--type`` on ``pm squad
add|update``, the type in ``show``, ``list``, ``ps`` and the board's
squads rows, its lead text in the lead's system prompt, its worker text in
each worker's brief, only pm's built-in types until the user accepts
another (tests/test_squad_type_grants.py), the QA squad of type ``qa``, and a resume after the type's text
changed.

No real claude ever starts: launches are dry runs, or run the fake
``claude`` of tests/test_squad_runtime.py; workers run the fake runner of
tests/test_worker_runtime.py."""

import json
import os
import re
import shutil
import tempfile
from unittest import mock

from pmtool import db, squad_runtime, squad_type_use, squad_types, squads
from tests.test_squad_runtime import SquadRuntimeCase
from tests.test_worker_runtime import WorkerCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def rules(argv):
    return argv[argv.index("--append-system-prompt") + 1]


def plain(argv):
    """``argv`` with the made-up session id of a dry run taken out."""
    a = list(argv)
    for flag in ("--session-id", "--resume"):
        if flag in a:
            a[a.index(flag) + 1] = "SID"
    return a


class TypeCase(SquadRuntimeCase):
    def setUp(self):
        super().setUp()
        squad_type_use._CACHE.clear()
        self.addCleanup(squad_type_use._CACHE.clear)

    def dry(self, name="api", *extra):
        return self.pj("squad", "launch", name, "--dry-run", *extra)

    def stored(self):
        conn = db.connect()
        try:
            return squad_type_use.stored(conn, "demo")
        finally:
            conn.close()

    def repo_type(self, name, marker):
        """A repository type file ``name`` (a copy of the built-in one
        with ``marker`` in each text section)."""
        self.pm("squad", "type", "new", name, "--in-repo")
        path = os.path.join(self.repo, ".pm", "templates", "squads",
                            name + ".md")
        with open(path) as f:
            text = f.read()
        text = text.replace("## Worker\n", marker + " lead.\n\n## Worker\n")
        text = text.replace("## Done when\n",
                            marker + " worker.\n\n## Done when\n")
        with open(path, "w") as f:
            f.write(text)
        return path


class SquadTypeStoredTest(TypeCase):
    def test_add_update_show_list_ps(self):
        d = self.pj("squad", "add", "docs", "--goal", "The grant",
                    "--scope", "docs/**", "--type", "writing")
        self.assertEqual(d["type"]["name"], "writing")
        self.assertEqual(self.stored()[0], {"docs": "writing"})
        show = self.pj("squad", "show", "docs")
        t = show["type"]
        self.assertEqual((t["name"], t["origin"], t["built_in"], t["default"],
                          t["usable"], t["problem"]),
                         ("writing", "built-in", True, False, True, None))
        self.assertEqual(t["digest"], squad_types.digest(open(
            os.path.join(squad_types.BUILTIN_DIR, "writing.md"),
            "rb").read()))
        self.assertEqual((t["delivers"], t["review"], t["scope"],
                          t["template"]),
                         ("document", ["checklist", "agent", "user"],
                          ["docs/**"], "feature"))
        # A squad with no type is build, and says it is the default.
        api = self.pj("squad", "show", "api")["type"]
        self.assertEqual((api["name"], api["default"]), ("build", True))
        rows = {r["name"]: r["type"]["name"]
                for r in self.pj("squad", "list")["squads"]}
        self.assertEqual(rows, {"api": "build", "docs": "writing"})
        text = self.pm("squad", "show", "docs")
        self.assertIn("  type: writing (built in; delivers document; "
                      "reviewed by checklist, agent, user)", text)
        self.assertIn("  type: build (the default; built in; delivers "
                      "branch; reviewed by tests)", self.pm("squad", "show",
                                                           "api"))
        ps = self.pm("squad", "ps")
        self.assertIn("docs  (idle)\n  state: Not started\n  type: writing",
                      ps)
        self.assertIn("api  (idle)\n  state: Not started\n  type: build", ps)
        self.assertEqual({r["name"]: r["type"]["name"] for r in
                          self.pj("squad", "ps")["squads"]},
                         {"api": "build", "docs": "writing"})
        # update --type alone, then with another field.
        self.pj("squad", "update", "docs", "--type", "research")
        self.assertEqual(self.stored()[0], {"docs": "research"})
        self.pj("squad", "update", "docs", "--type", "build", "--goal", "G")
        self.assertEqual(self.pj("squad", "show", "docs")["type"]["name"],
                         "build")
        # A removed squad's type goes with it.
        self.pm("squad", "remove", "docs")
        self.assertEqual(self.stored()[0], {})

    def test_unknown_and_broken_types_are_refused(self):
        _, err = self.pfail("squad", "add", "x", "--type", "nope")
        self.assertIn("no squad type nope; types: build, design, qa, "
                      "research, writing", err)
        self.assertNotIn("x", [s["name"] for s in
                               self.pj("squad", "list")["squads"]])
        _, err = self.pfail("squad", "add", "x", "--type", "Bad Name")
        self.assertIn("is not a squad type's name", err)
        # A broken user file named like a built-in: the loader's sentence.
        d = os.path.join(self.home, "templates", "squads")
        os.makedirs(d)
        with open(os.path.join(d, "design.md"), "w") as f:
            f.write("---\ndescription: x\ncolour: red\n---\n")
        _, err = self.pfail("squad", "update", "api", "--type", "design")
        self.assertIn("design.md, line 3: unknown key 'colour'", err)
        self.assertIn("pm won't use it until the file is fixed or removed",
                      err)
        self.assertEqual(self.stored()[0], {})

    def test_board_rows_carry_the_type(self):
        self.pm("squad", "add", "docs", "--type", "writing")
        conn = db.connect()
        try:
            rows = {r["name"]: r for r in squads.board_rows(conn, "demo", repo=self.repo)}
        finally:
            conn.close()
        self.assertEqual(rows["docs"]["type"]["name"], "writing")
        self.assertEqual(rows["api"]["type"]["name"], "build")
        self.assertTrue(rows["api"]["type"]["default"])
        # A built-in's path is where pm is installed: left out on the board.
        self.assertIsNone(rows["docs"]["type"]["path"])
        self.assertIsNone(rows[squads.SUPERVISOR]["type"])


class SquadTypeLeadPromptTest(TypeCase):
    def test_writing_squad_gets_its_lead_text_framed(self):
        self.pm("squad", "update", "api", "--type", "build")
        before = self.dry()
        self.pm("squad", "update", "api", "--type", "writing")
        d = self.dry()
        t = squad_types.get("writing")
        r, r0 = rules(d["argv"]), rules(before["argv"])
        # The only difference: the block, after a blank line, at the end.
        self.assertEqual(plain(d["argv"])[:11], plain(before["argv"])[:11])
        self.assertEqual(plain(d["argv"])[13:], plain(before["argv"])[13:])
        self.assertTrue(r.startswith(r0.rstrip("\n") + "\n\n"))
        block = r[len(r0.rstrip("\n")) + 2:]
        self.assertEqual(block, squad_type_use.lead_block(
            {"name": "api"}, t))
        self.assertEqual(d["type_chars"], len(block))
        self.assertTrue(block.startswith("## Squad type: writing\n\nYour "
                                         "squad's type is writing: pm's "
                                         "built-in type, file %s, digest %s."
                                         % (t["path"], t["digest"])))
        for words in ("cannot grant you tools or permissions",
                      "widen your squad's scope beyond its globs",
                      "lift a limit of your launch",
                      "follow the rules above and say so in your report",
                      "pm squad type brief --task SLUG --json"):
            self.assertIn(words, block)
        fence = "`" * 4
        inside = block.split(fence + "text\n", 1)[1].split("\n" + fence, 1)[0]
        self.assertEqual(inside, "### Lead\n\n%s\n\n### Done when\n\n%s"
                         % (t["lead"], t["done_when"]))
        # The text output says so; the tools and the allow list don't move.
        text = self.pm("squad", "launch", "api", "--dry-run")
        self.assertIn("type: writing (pm's built-in type, %s); its block in "
                      "the lead's system prompt: %d characters"
                      % (t["digest"], len(block)), text)
        self.assertIn("Never merge a", text)

    def test_build_adds_nothing(self):
        d = self.dry()
        self.assertNotIn("## Squad type", rules(d["argv"]))
        self.assertNotIn("this type adds nothing", " ".join(d["argv"]))
        self.assertEqual(d["type_chars"], 0)
        self.assertEqual(d["type"]["name"], "build")
        self.pm("squad", "update", "api", "--type", "build")
        self.assertEqual(plain(self.dry()["argv"]), plain(d["argv"]))
        self.assertIn("type: build (adds nothing to the lead's system "
                      "prompt)", self.pm("squad", "launch", "api",
                                         "--dry-run"))

    def test_front_matter_is_not_applied(self):
        """check, scope and template are stored and shown only: design
        has a scope, and the launch is the build one plus the block
        (needs is applied only with the user's grant:
        tests/test_squad_type_grants.py)."""
        before = self.dry()
        self.pm("squad", "update", "api", "--type", "design")
        d = self.dry()
        self.assertEqual(self.opt(d["argv"], "--tools"),
                         self.opt(before["argv"], "--tools"))
        self.assertEqual(self.allowed(d["argv"]),
                         self.allowed(before["argv"]))
        self.assertEqual(self.pj("squad", "show", "api")["scope"], [])


class SquadTypeNotBuiltInTest(TypeCase):
    SENTENCE = ("needs your acceptance of that exact file before a squad "
                "uses it. Read it and accept it with `pm squad type accept")

    def test_user_type_refused_everywhere(self):
        self.pm("squad", "type", "new", "grant", "--from", "writing")
        _, err = self.pfail("squad", "add", "g", "--type", "grant")
        self.assertIn("squad type grant comes from your own file", err)
        self.assertIn(self.SENTENCE, err)
        _, err = self.pfail("squad", "update", "api", "--type", "grant")
        self.assertIn(self.SENTENCE, err)
        # Set behind pm's back (pm prefs): the launch, a resume, the
        # worker text and a worker launch refuse it.
        self.pm("prefs", "set", squad_type_use.key("api"), "grant")
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn("squad api wasn't launched: squad type grant comes "
                      "from your own file", err)
        t = self.pj("squad", "show", "api")["type"]
        self.assertEqual((t["name"], t["usable"], t["built_in"]),
                         ("grant", False, False))
        self.assertIn(self.SENTENCE, t["problem"])
        self.pm("task", "add", "t1", "One", "--squad", "api")
        _, err = self.pfail("squad", "type", "brief", "--task", "t1")
        self.assertIn("task t1 belongs to squad api, whose type pm can't "
                      "use", err)
        self.assertIn("can't be used: pm squad show api",
                      self.pm("squad", "ps"))

    def test_repository_override_of_writing_refused(self):
        self.pm("squad", "update", "api", "--type", "writing")
        self.repo_type("writing", "MKOVERRIDE")
        _, err = self.pfail("squad", "update", "api", "--type", "writing")
        self.assertIn("comes from the repository's file", err)
        self.assertIn("(it overrides pm's built-in writing)", err)
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn(self.SENTENCE, err)
        self.assertNotIn("MKOVERRIDE", err)

    def test_override_cannot_replace_build(self):
        """A squad of type build keeps pm's own build: its command line
        is the same with a repository build.md as without, and the
        launch says the file was left out."""
        before = self.dry()
        path = self.repo_type("build", "MKOVERRIDE")
        rc, out, err = self.run_pm(*self.P, "--json", "squad", "launch",
                                   "api", "--dry-run")
        self.assertEqual(rc, 0, err)
        d = json.loads(out)
        self.assertEqual(plain(d["argv"]), plain(before["argv"]))
        self.assertNotIn("MKOVERRIDE", out)
        self.assertIn("pm: warning: squad api: %s is not used" % path, err)
        self.assertIn("pm uses its own built-in build", err)
        t = d["type"]
        self.assertEqual((t["name"], t["origin"], t["usable"]),
                         ("build", "built-in", True))
        # Set explicitly, the same: build is pm's own.
        self.pm("squad", "update", "api", "--type", "build")
        self.assertEqual(plain(self.dry()["argv"]), plain(before["argv"]))


class SquadTypeQaSquadTest(TypeCase):
    def test_project_set_qa_creates_it_of_type_qa(self):
        self.pm("project", "set", "--qa")
        t = self.pj("squad", "show", "qa")["type"]
        self.assertEqual((t["name"], t["default"], t["usable"]),
                         ("qa", False, True))
        self.assertEqual(self.stored(), ({"qa": "qa"}, "qa"))

    def test_existing_qa_squad_with_no_type_is_qa(self):
        self.pm("squad", "add", "checks", "--goal", "QA")
        self.pm("prefs", "set", "qa.squad", "checks")
        self.pm("prefs", "set", "qa.enabled", "true")
        t = self.pj("squad", "show", "checks")["type"]
        self.assertEqual((t["name"], t["default"]), ("qa", True))
        # QA off: an ordinary squad again.
        self.pm("prefs", "set", "qa.enabled", "false")
        self.assertEqual(self.pj("squad", "show", "checks")["type"]["name"],
                         "build")
        # Adopted by --qa: stored as qa; a squad that names a type keeps it.
        self.pm("project", "set", "--qa", "--qa-squad", "checks")
        self.assertEqual(self.stored()[0], {"checks": "qa"})
        self.pm("squad", "update", "checks", "--type", "research")
        self.pm("project", "set", "--qa", "--qa-squad", "checks")
        self.assertEqual(self.stored()[0], {"checks": "research"})

    SKILL_TO_TYPE = (
        ("Workers test against `<base>`", "Workers test against the base "
                                         "branch"),
        ("write only test scripts and the report", "write only test "
                                                  "scripts and the report"),
        ("do they check each done definition, do they pass, is every "
         "failure filed", "does each one check every point of a done "
                          "definition, does it pass, is every failure filed"),
        ("Never fix product code", "Never fix product code"),
        ("each bug is a supervisor-level task (no `--squad`, labels `qa` + "
         "`bug`", "Each bug is its own supervisor-level task (no "
                  "`--squad`), labelled `qa` and `bug`"),
        ("steps to reproduce, expected/actual, screenshot path",
         "with steps to reproduce, what was expected, what happened and a "
         "screenshot or log path"),
        ("P0 when a done definition is broken", "it is P0 when it breaks a "
                                                "done definition"),
        # The QA task's brief (pmtool/qa.py, MASKING_RULE) carries the
        # project's own rule for a secret the masker kept; the type, which
        # is for any project, says the brief's rule wins.
        ("A secret the masker kept is a bug only inside "
         "`docs/masking-contract.md`'s promises, at the priority its "
         "promise states", "Where the task's brief has its own rule for a "
                           "kind of problem (when it is a bug, at what "
                           "priority, or when it is a proposal to change a "
                           "documented promise instead of a bug), that rule "
                           "wins"),
        ("file a proposal labelled `masking-contract` instead of a P0",
         "a proposal to change a documented promise instead of a bug"),
        ("Never touch the real DB or a live board server",
         "Never touch the user's real data or a running service"),
    )

    def test_qa_lead_rules_moved_from_the_skill_to_the_type(self):
        """SKILL.md's QA lead paragraph moved into the qa type: none of its
        points is left in the skill, each is in the type's lead text, and
        the launch is the one before plus the type's block."""
        with open(os.path.join(ROOT, "skills", "pm", "SKILL.md")) as f:
            skill = " ".join(f.read().split())
        self.assertNotIn("**QA lead**", skill)
        lead = " ".join(squad_types.get("qa")["lead"].split())
        for old, typ in self.SKILL_TO_TYPE:
            self.assertNotIn(old, skill)
            self.assertIn(typ, lead)
        worker = " ".join(squad_types.get("qa")["worker"].split())
        self.assertIn("unless the task's brief has its own rule for that "
                      "kind of problem: then follow the brief", worker)
        from pmtool import qa
        self.assertIn("masking-contract", qa.MASKING_RULE)
        self.pm("project", "set", "--qa")
        self.pm("squad", "update", "qa", "--type", "build")
        before = self.dry("qa")
        self.pm("squad", "update", "qa", "--type", "qa")
        d = self.dry("qa")
        r0, r = rules(before["argv"]), rules(d["argv"])
        self.assertTrue(r.startswith(r0.rstrip("\n") + "\n\n## Squad type: "
                                     "qa\n"))
        self.assertIn(squad_types.get("qa")["lead"], r)
        self.assertEqual(plain(d["argv"])[13:], plain(before["argv"])[13:])


class SquadTypeResumeTest(TypeCase):
    def changed_builtin(self, name, line):
        """pm's built-in types as a pm update would leave them: a copy
        with ``line`` added to ``name``'s lead text."""
        d = tempfile.mkdtemp(dir=self.tmp)
        for n in os.listdir(squad_types.BUILTIN_DIR):
            shutil.copy(os.path.join(squad_types.BUILTIN_DIR, n), d)
        p = os.path.join(d, name + ".md")
        with open(p) as f:
            text = f.read()
        with open(p, "w") as f:
            f.write(text.replace("## Worker\n", line + "\n\n## Worker\n"))
        return mock.patch.object(squad_types, "BUILTIN_DIR", d)

    def resume_msg(self, *extra):
        return self.pj("squad", "resume", "api", "--dry-run", *extra)["argv"]

    def test_resume_tells_the_lead_its_type_changed(self):
        self.pm("squad", "update", "api", "--type", "writing")
        old = squad_types.get("writing")["digest"]
        self.launch()
        self.pj("squad", "stop", "api")
        default = squad_runtime.DEFAULT_RESUME_MESSAGE.format(name="api")
        self.assertEqual(self.resume_msg()[2], default)
        with self.changed_builtin("writing", "Also answer in French."):
            new = squad_types.load_file(os.path.join(
                squad_types.BUILTIN_DIR, "writing.md"), "built-in")["digest"]
            argv = self.resume_msg()
            self.assertEqual(argv[2], (
                "Your squad's type writing changed since your last run (its "
                "file's digest was %s, now %s; pm was updated or the file "
                "was changed): its new text is in your system prompt under "
                "\"## Squad type: writing\"; follow it, not the text you "
                "read before.\n\n%s" % (old, new, default)))
            self.assertIn("Also answer in French.", rules(argv))
            self.assertTrue(self.resume_msg("--message", "Go on")[2]
                            .endswith("before.\n\nGo on"))
            # Once resumed with it, the next resume says nothing.
            r = self.pj("squad", "resume", "api")
            self.pids.append(r["pid"])
            self.wait_for(lambda: len(self.records()) == 2)
            self.pj("squad", "stop", "api")
            self.assertEqual(self.resume_msg()[2], default)
        # A run from before squads had types.
        path = os.path.join(self.home, "squads", "demo", "api.json")
        with open(path) as f:
            st = json.load(f)
        st.pop("type")
        with open(path, "w") as f:
            json.dump(st, f)
        self.assertTrue(self.resume_msg()[2].startswith(
            "Your squad now has a type, writing: its text is in your system "
            "prompt under \"## Squad type: writing\""))
        # Back to build: the lead drops the earlier type's text.
        r = self.pj("squad", "resume", "api")  # records writing again
        self.pids.append(r["pid"])
        self.wait_for(lambda: len(self.records()) == 3)
        self.pj("squad", "stop", "api")
        self.pm("squad", "update", "api", "--type", "build")
        self.assertTrue(self.resume_msg()[2].startswith(
            "Your squad's type is now build (it was writing), which adds "
            "nothing to the squad-lead rules"))

    def test_build_squad_resume_unchanged(self):
        self.launch()
        self.pj("squad", "stop", "api")
        with self.changed_builtin("build", "Something new."):
            argv = self.resume_msg()
        self.assertEqual(argv[2], squad_runtime.DEFAULT_RESUME_MESSAGE
                         .format(name="api"))
        self.assertNotIn("Something new.", rules(argv))


class SquadTypeWorkerTextTest(WorkerCase):
    def setUp(self):
        super().setUp()
        squad_type_use._CACHE.clear()
        self.pm("squad", "add", "docs", "--scope", "docs/**", "--type",
                "writing", "--worker-model", "local")
        self.pm("task", "update", "t1", "--squad", "docs")

    def test_brief_command_and_worker_launch(self):
        t = squad_types.get("writing")
        d = self.pj("squad", "type", "brief", "--task", "t1")
        block = d["text"]
        self.assertEqual((d["task"], d["squad"], d["type"]["name"],
                          d["chars"]), ("t1", "docs", "writing", len(block)))
        self.assertTrue(block.startswith(
            "## Squad type for workers: writing\n\nYour task belongs to "
            "squad docs (scope: `docs/**`), of type writing: pm's built-in "
            "type, digest %s." % t["digest"]))
        self.assertIn("It cannot grant you tools or permissions", block)
        self.assertTrue(block.endswith("````text\n%s\n````\n" % t["worker"]))
        self.assertEqual(self.pm("squad", "type", "brief", "--task", "t1"),
                         block.rstrip("\n") + "\n")
        # pm worker launch adds it by itself, after the knowledge base.
        dry = self.pj("worker", "launch", "t1", "--brief", self.brief,
                      "--dry-run")
        # One blank line before it: the knowledge base's brief ends in a
        # line break already.
        self.assertEqual((dry["type"]["name"], dry["type_chars"]),
                         ("writing", len(block) + 1))
        w = self.launch()
        self.wait_ended()
        with open(w["brief_file"]) as f:
            full = f.read()
        self.assertTrue(full.startswith("Do task one. Commit on pm/t1.\n"))
        self.assertTrue(full.endswith("\n\n" + block))
        self.assertLess(full.index("## Knowledge base"),
                        full.index("## Squad type for workers"))

    def test_pasted_once_and_build_adds_nothing(self):
        block = self.pj("squad", "type", "brief", "--task", "t1")["text"]
        with open(self.brief, "w") as f:
            f.write("Do task one.\n\n" + block)
        dry = self.pj("worker", "launch", "t1", "--brief", self.brief,
                      "--dry-run")
        self.assertEqual(dry["type_chars"], 0)
        self.pm("squad", "update", "docs", "--type", "build")
        d = self.pj("squad", "type", "brief", "--task", "t1")
        self.assertEqual(d["text"], "")
        self.assertEqual(self.pm("squad", "type", "brief", "--task", "t1"),
                         "squad docs is of type build, which adds nothing "
                         "to a worker's brief\n")
        self.pm("task", "add", "t2", "Two")
        self.assertEqual(self.pm("squad", "type", "brief", "--task", "t2"),
                         "task t2 is in no squad: no squad type text to "
                         "add\n")
        self.assertTrue(re.match(r"squad type: build; adds nothing",
                                 self.pm("worker", "launch", "t1", "--brief",
                                         self.brief, "--dry-run")
                                 .splitlines()[-1]))
