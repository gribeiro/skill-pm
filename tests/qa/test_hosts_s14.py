"""QA Sprint 14, host integrations (qa-s14-hosts-security): the Antigravity
(PR #1, merge 1826ef5) and Codex (PR #2, merge 8a2fb98) support on main.

1. ``install.sh`` against a temp ``HOME`` (``PATH`` of system folders only,
   no ``PM_HOME``/``PM_DB``): every flag alone and combined, re-runs, a
   second flag on top of a first, ``-h``/``--help`` (also next to other
   flags), unknown flags, ``--uninstall`` (since standalone-home, b068eda:
   the one install is ~/.servicepm/app and every host links into it), the
   PATH note, backups of a real file or folder for every
   host, the linked skill and plugin manifest, the installed ``pm``. After
   every run: what landed where (the whole temp tree), every link points
   into this checkout, and nothing changed in the real home's install
   folders (lstat before and after, read only) or in this checkout.
2. Agent detection, for each marker pmtool reads (``PM_AGENT``,
   ``CLAUDECODE``, ``ANTIGRAVITY_AGENT``, ``CODEX_THREAD_ID``: grep of
   pmtool/), each set to a real value, ``1``, ``0``, a blank, ``false``,
   empty and unset, alone and combined:
   - masking: an agent's ``pm task add --detail`` with a planted key is
     masked; with no marker at a terminal it is kept as typed, with a
     warning (also ``task update --notes``, ``comment add``, ``triage
     add``, ``request add``);
   - plugin trust: ``pm plugin add`` / ``enable`` and the hooks-bridge's
     ``pm hooks add`` refused for every marker even at a terminal with
     ``PM_PLUGIN_TRUST=1``, allowed with none;
   - child processes: ``squad_runtime.lead_env`` / ``assistant.env_for``
     drop every host marker and set ``PM_AGENT=1``.

Every ``pm`` runs as ``bin/pm`` with a temp ``PM_DB``, ``PM_HOME`` and
``HOME`` and every host variable removed from the environment
(scripts/qa/s14_hosts_lib.py); planted keys are built at run time. Never
run against the real HOME, the real DB or the live board.

Run: python3 -m unittest discover -s tests/qa -t . -p test_hosts_s14.py
Report: docs/qa/sprint-14/hosts.md.
"""

import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s14_hosts_lib as lib  # noqa: E402

FLAGS = ("--claude", "--codex", "--antigravity")


def _git_status():
    p = subprocess.run(["git", "-C", ROOT, "status", "--porcelain",
                        "--ignored=no"], capture_output=True, text=True)
    return p.stdout


# ------------------------------------------------------------ install.sh

class InstallCase(unittest.TestCase):
    """Each test gets a fresh temp root with an empty fake HOME; the real
    home's install folders and this checkout are compared before and
    after."""

    @classmethod
    def setUpClass(cls):
        cls.real_before = lib.real_home_snapshot()
        cls.git_before = _git_status()

    def setUp(self):
        self.box = lib.InstallBox()
        self.addCleanup(self.box.cleanup)

    def tearDown(self):
        self.assertEqual(lib.real_home_snapshot(), self.real_before,
                         "the real home's install folders changed")

    @classmethod
    def tearDownClass(cls):
        if _git_status() != cls.git_before:
            raise AssertionError("install.sh changed this checkout")

    def install(self, *flags, rc=0, **kw):
        code, out, err = self.box.run(*flags, **kw)
        self.assertEqual(code, rc, "install.sh %s: %s%s" % (flags, out, err))
        return out, err

    def assertLinks(self, flags):
        """Exactly the expected links (and their parent folders) under the
        temp root, each pointing at its source in this checkout. Since
        standalone-home (b068eda): ~/.servicepm/app -> this checkout, and
        each host's link points into it (updated by qa-s15-tidy)."""
        want = lib.expected_hosts(flags)
        self.assertEqual(self.box.hosts_linked(), want, flags)
        tree = self.box.tree()
        links = {k: v[1] for k, v in tree.items() if v[0] == "link"}
        exp = {os.path.relpath(self.box.target(h), self.box.tmp):
               self.box.link_text(h) for h, on in want.items() if on}
        exp[os.path.relpath(self.box.app(), self.box.tmp)] = \
            self.box.link_text("app")
        self.assertEqual(links, exp, "links under the temp root")
        files = [k for k, v in tree.items() if v[0] == "file"]
        self.assertEqual(files, [], "files written")
        dirs = {k for k, v in tree.items() if v[0] == "dir"}
        allowed = {"home", "cwd"}
        for rel in exp:
            parts = rel.split(os.sep)
            allowed |= {os.sep.join(parts[:i]) for i in range(1, len(parts))}
        self.assertEqual(dirs - allowed, set(), "unexpected folders")
        for target in links.values():
            self.assertTrue(os.path.realpath(target).startswith(
                os.path.realpath(ROOT)), target)


class InstallFlags(InstallCase):
    def test_each_flag_set(self):
        for flags in lib.FLAG_SETS:
            with self.subTest(flags=flags):
                box = lib.InstallBox()
                self.addCleanup(box.cleanup)
                self.box = box
                out, err = self.install(*flags)
                self.assertEqual(err, "")
                self.assertLinks(flags)
                want = lib.expected_hosts(flags)
                for h, on in want.items():
                    line = "Linked %s -> %s" % (box.target(h),
                                                box.link_text(h))
                    (self.assertIn if on else self.assertNotIn)(line, out)
                self.assertIn("Linked %s -> %s" % (box.app(),
                                                   box.link_text("app")), out)
                self.assertIn("is not on your PATH", out)

    def test_rerun_is_idempotent(self):
        for flags in ((), ("--codex",), ("--antigravity",),
                      ("--claude", "--codex")):
            with self.subTest(flags=flags):
                box = lib.InstallBox()
                self.addCleanup(box.cleanup)
                self.box = box
                out1, _ = self.install(*flags)
                tree1 = box.tree()
                out2, _ = self.install(*flags)
                out3, _ = self.install(*flags)
                self.assertEqual(box.tree(), tree1)
                self.assertNotIn("Moved", out2 + out3)
                self.assertEqual(out1, out2)
                self.assertFalse([k for k in box.tree() if ".bak." in k])

    def test_second_flag_adds_without_removing(self):
        self.install("--codex")
        self.install("--antigravity")
        self.assertLinks(("--codex", "--antigravity"))
        self.install("--claude")
        self.assertLinks(())

    def test_no_flag_after_one_flag(self):
        self.install("--claude")
        self.install()
        self.assertLinks(())

    def test_path_note(self):
        bindir = os.path.join(self.box.home, ".local", "bin")
        out, _ = self.install("--codex", path=bindir + ":" + lib.SYSTEM_PATH)
        self.assertNotIn("not on your PATH", out)
        out, _ = self.install("--codex", path=lib.SYSTEM_PATH + ":" + bindir)
        self.assertNotIn("not on your PATH", out)
        out, _ = self.install("--codex")
        self.assertIn("Note: %s is not on your PATH" % bindir, out)

    def test_home_with_spaces(self):
        box = lib.InstallBox(home_name="my home dir")
        self.addCleanup(box.cleanup)
        self.box = box
        self.install()
        self.assertLinks(())


class InstallHelpAndErrors(InstallCase):
    def test_help(self):
        for args in (("-h",), ("--help",), ("--claude", "--help"),
                     ("--help", "--bogus"), ("--codex", "-h", "--claude")):
            with self.subTest(args=args):
                out, err = self.install(*args)
                self.assertIn("Usage: ./install.sh [--claude] [--codex] "
                              "[--antigravity]", out)
                self.assertIn("Claude Code, Codex and Antigravity", out)
                self.assertEqual(self.box.tree(), {"home": ("dir",),
                                                   "cwd": ("dir",)},
                                 "--help wrote something")

    def test_unknown_options_write_nothing(self):
        # --uninstall is an option since standalone-home (b068eda), so it
        # left this list; the message names it (updated by qa-s15-tidy),
        # and --force since install-from-worktree-moves-install (0dcb760;
        # updated by qa-s19-land-what-is-done).
        for args in (("--bogus",), ("--remove",), ("--UNINSTALL",),
                     ("uninstall",), ("--CLAUDE",), ("-c",), ("",),
                     ("--claude=1",), ("--codex,--claude",), ("claude",),
                     ("--gemini",), ("--claude", "--bogus"),
                     ("--codex", "--antigravity", "--x"),
                     ("--bogus", "--help"), ("--uninstall", "--bogus")):
            with self.subTest(args=args):
                out, err = self.install(*args, rc=2)
                # The message names the bad option and every option there is,
                # in any order or wording (was the exact line, which broke
                # each time install.sh gained an option; qa-unpin-brittle-
                # tests).
                bad = [a for a in args
                       if a not in FLAGS + ("--uninstall",)][0]
                self.assertIn("Unknown option: %s" % bad, err)
                for opt in ("--claude", "--codex", "--antigravity",
                            "--uninstall", "--force"):
                    self.assertRegex(err, r"\(use [^\n]*%s\b" % re.escape(opt),
                                     opt)
                self.assertEqual(out, "")
                self.assertEqual(self.box.tree(), {"home": ("dir",),
                                                   "cwd": ("dir",)})

    # Was test_no_uninstall_offered (Sprint 14: install.sh had none).
    # standalone-home (b068eda) added --uninstall: it removes only the
    # links that still point at the install or this checkout, and never the
    # data (updated by qa-s15-tidy).
    def test_uninstall_removes_only_its_links(self):
        out, _ = self.install("--help")
        self.assertIn("--uninstall", out)
        self.install()
        data = os.path.join(self.box.home, ".skillpm", "pm.db")
        with open(data, "w") as f:
            f.write("data\n")
        # A host link pointing elsewhere is left.
        other = os.path.join(self.box.tmp, "other-checkout")
        os.makedirs(other)
        os.remove(self.box.target("codex"))
        os.symlink(other, self.box.target("codex"))
        out, _ = self.install("--uninstall")
        self.assertIn("Left %s" % self.box.target("codex"), out)
        for h in ("claude", "antigravity", "cli"):
            self.assertIn("Removed %s" % self.box.target(h), out)
            self.assertFalse(os.path.lexists(self.box.target(h)), h)
        self.assertFalse(os.path.lexists(self.box.app()))
        self.assertTrue(os.path.islink(self.box.target("codex")))
        with open(data) as f:
            self.assertEqual(f.read(), "data\n")
        links = [k for k, v in self.box.tree().items() if v[0] == "link"]
        self.assertEqual(links, [os.path.relpath(self.box.target("codex"),
                                                 self.box.tmp)])

    def test_uninstall_one_host(self):
        self.install()
        out, _ = self.install("--claude", "--uninstall")
        self.assertIn("Removed %s" % self.box.target("claude"), out)
        self.assertFalse(os.path.lexists(self.box.target("claude")))
        want = lib.expected_hosts(())
        want["claude"] = False
        self.assertEqual(self.box.hosts_linked(), want)
        self.assertTrue(os.path.islink(self.box.app()))


class InstallBackups(InstallCase):
    def test_real_folder_or_file_backed_up_for_each_host(self):
        for host in lib.TARGETS:
            t = self.box.target(host)
            if host == "cli":
                os.makedirs(os.path.dirname(t), exist_ok=True)
                with open(t, "w") as f:
                    f.write("old\n")
            else:
                os.makedirs(t)
                with open(os.path.join(t, "keep.txt"), "w") as f:
                    f.write("old\n")
        out, _ = self.install()
        self.assertEqual(out.count("Moved existing"), 4)
        self.assertEqual(self.box.hosts_linked(),
                         lib.expected_hosts(()))
        for host in lib.TARGETS:
            t = self.box.target(host)
            baks = [n for n in os.listdir(os.path.dirname(t))
                    if n.startswith(os.path.basename(t) + ".bak.")]
            self.assertEqual(len(baks), 1, host)
            bak = os.path.join(os.path.dirname(t), baks[0])
            path = bak if host == "cli" else os.path.join(bak, "keep.txt")
            with open(path) as f:
                self.assertEqual(f.read(), "old\n")
        out, _ = self.install()
        self.assertNotIn("Moved", out)

    def test_flag_backs_up_only_its_host(self):
        for host in ("claude", "codex"):
            os.makedirs(self.box.target(host))
        out, _ = self.install("--codex")
        self.assertEqual(out.count("Moved existing"), 1)
        self.assertTrue(os.path.isdir(self.box.target("claude")) and
                        not os.path.islink(self.box.target("claude")))

    def test_link_to_elsewhere_is_replaced_without_backup(self):
        # by design ("Safe to run again"): only a real file/dir is kept
        other = os.path.join(self.box.tmp, "other-checkout")
        os.makedirs(other)
        t = self.box.target("codex")
        os.makedirs(os.path.dirname(t))
        os.symlink(other, t)
        out, _ = self.install("--codex")
        self.assertNotIn("Moved", out)
        self.assertEqual(os.path.realpath(t), lib.SOURCES["codex"])
        self.assertTrue(os.path.isdir(other))

    def test_dangling_link_replaced(self):
        t = self.box.target("cli")
        os.makedirs(os.path.dirname(t))
        os.symlink(os.path.join(self.box.tmp, "gone"), t)
        self.install("--claude")
        self.assertEqual(os.path.realpath(t), lib.SOURCES["cli"])


class InstalledContent(InstallCase):
    def test_codex_and_claude_skill(self):
        self.install("--codex", "--claude")
        for host in ("codex", "claude"):
            with open(os.path.join(self.box.target(host), "SKILL.md")) as f:
                head = f.read(400)
            self.assertTrue(head.startswith("---\n"), host)
            self.assertRegex(head, r"\nname: pm\n")

    def test_antigravity_plugin(self):
        self.install("--antigravity")
        t = self.box.target("antigravity")
        with open(os.path.join(t, "plugin.json")) as f:
            m = json.load(f)
        self.assertEqual(m["name"], "skillpm")
        self.assertTrue(os.path.isfile(os.path.join(t, m["logo"])))
        self.assertTrue(os.path.isfile(os.path.join(t, "skills", "pm",
                                                    "SKILL.md")))

    def test_installed_pm_runs_with_temp_db(self):
        self.install("--codex")
        pm = self.box.target("cli")
        env = {"HOME": self.box.home, "PATH": lib.SYSTEM_PATH,
               "PM_DB": os.path.join(self.box.tmp, "t.db"),
               "PM_HOME": os.path.join(self.box.tmp, "pmh"),
               # an env built from nothing: no Insights analyst (qa-s19-tidy)
               "PM_INSIGHTS_AUTO": "0", "PM_SECRETS": "file"}
        p = subprocess.run([pm, "--version"], env=env, cwd=self.box.cwd,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.startswith("pm "))
        p = subprocess.run([pm, "-p", "x", "status"], env=env,
                           cwd=self.box.cwd, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(env["PM_DB"]))


# ------------------------------------------------------------ agent markers

W = None


def setUpModule():
    global W
    W = lib.World14(prefix="qa-s14-hosts-")
    try:
        W.make_repo()
        W.pm("task", "add", "s14-holder", "Holder", env={"PM_AGENT": None},
             agent=False)
    except BaseException:
        W.cleanup()
        W = None
        raise


def tearDownModule():
    if W is not None and not os.environ.get("QA_S14_KEEP"):
        W.cleanup()


_N = [0]


def _slug(prefix):
    _N[0] += 1
    return "%s-%d" % (prefix, _N[0])


def plant_detail(markers, tty=True):
    """pm task add --detail with a planted key: ``(masked, warned, rc)``."""
    slug = _slug("s14-m")
    key, probes = lib.make("sk-ant", "s14/plant/" + slug)
    code, out, err = W.run14(["task", "add", slug, "Plant", "--detail",
                              "key " + key], markers=markers, tty=tty)
    shown = W.run14(["--json", "task", "show", slug], record=False)[1]
    stored = W.where(probes)
    if stored:
        assert probes[0] in shown, "stored but not shown?"
    return not stored, "looks like it contains a secret" in err, code


class MaskingMarkers(unittest.TestCase):
    """Who writes: an agent (any marker set to a non-empty value) is
    masked, a person at a terminal (no marker) keeps their text with a
    warning."""

    def test_each_marker_each_form(self):
        for m in lib.MARKERS:
            for form in lib.FORMS:
                with self.subTest(marker=m, form=form):
                    masked, warned, code = plant_detail(lib.marker_env(m,
                                                                       form))
                    self.assertEqual(code, 0)
                    if lib.is_agent_form(form):
                        self.assertTrue(masked, "kept as an agent")
                        self.assertFalse(warned)
                    else:
                        self.assertFalse(masked, "masked a person's text")
                        self.assertTrue(warned, "no warning")

    def test_no_terminal_is_an_agent(self):
        masked, warned, _ = plant_detail({}, tty=False)
        self.assertTrue(masked)

    def test_combined(self):
        real = {m: lib.REAL_VALUE[m] for m in lib.MARKERS}
        cases = [("all four", real, True),
                 ("all empty", {m: "" for m in lib.MARKERS}, False),
                 ("all zero", {m: "0" for m in lib.MARKERS}, True)]
        for m in lib.MARKERS:
            one = {k: "" for k in lib.MARKERS}
            one[m] = lib.REAL_VALUE[m]
            cases.append((m + " set, others empty", one, True))
        cases.append(("codex + antigravity", {
            "CODEX_THREAD_ID": lib.REAL_VALUE["CODEX_THREAD_ID"],
            "ANTIGRAVITY_AGENT": "1"}, True))
        cases.append(("PM_AGENT empty + CLAUDECODE 0",
                      {"PM_AGENT": "", "CLAUDECODE": "0"}, True))
        for name, env, agent in cases:
            with self.subTest(name):
                masked, warned, _ = plant_detail(env)
                self.assertEqual(masked, agent)
                self.assertEqual(warned, not agent)

    def test_author_flag_is_an_agent_without_markers(self):
        key, probes = lib.make("sk-ant", "s14/author-worker")
        code, _, err = W.run14(["comment", "add", "s14-holder", "key " + key,
                                "--author", "worker"], tty=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(W.where(probes), [])

    def _paths(self, markers):
        """``{path: probes stored?}`` for the other writer paths."""
        out = {}
        tag = _slug("s14-p")
        k = {n: lib.make("sk-ant", "s14/%s/%s" % (tag, n))
             for n in ("notes", "comment", "triage", "request")}
        W.run14(["task", "update", "s14-holder", "--notes",
                 "n " + k["notes"][0]], markers=markers, tty=True)
        W.run14(["comment", "add", "s14-holder", "c " + k["comment"][0],
                 "--author", "you"], markers=markers, tty=True)
        W.run14(["triage", "add", "T " + tag, "--detail",
                 "t " + k["triage"][0]], markers=markers, tty=True)
        W.run14(["request", "add", "r " + k["request"][0], "--no-assistant"],
                markers=markers, tty=True)
        for n, (_, probes) in k.items():
            out[n] = bool(W.where(probes))
        return out

    def test_other_writer_paths(self):
        for m in lib.MARKERS:
            with self.subTest(marker=m):
                got = self._paths({m: lib.REAL_VALUE[m]})
                self.assertEqual(got, {n: False for n in got}, "kept")
        got = self._paths({})
        # triage add's --source is always an agent (worker, pm or qa)
        self.assertEqual(got, {"notes": True, "comment": True,
                               "triage": False, "request": True},
                         "a person's text at a terminal")


class PluginTrustMarkers(unittest.TestCase):
    """pm plugin add/enable: refused for every agent form of every marker,
    even with stdin and stdout terminals and PM_PLUGIN_TRUST=1; allowed
    with no marker."""

    @classmethod
    def setUpClass(cls):
        cls.base = W.make_plugin("s14-base")
        code, out, err = W.run14(["plugin", "add", cls.base], trust=True)
        assert code == 0, out + err

    def _add(self, markers, **kw):
        name = _slug("s14-plug")
        src = W.make_plugin(name)
        code, out, err = W.run14(["plugin", "add", src], markers=markers, **kw)
        return code, out + err, W.plugin_state(name)

    def _enable(self, markers, **kw):
        code, out, err = W.run14(["plugin", "enable", "s14-base"],
                                 markers=markers, **kw)
        state = W.plugin_state("s14-base")
        W.run14(["plugin", "disable", "s14-base"], record=False)
        return code, out + err, state

    def test_add_and_enable_each_marker_each_form(self):
        for m in lib.MARKERS:
            for form in lib.FORMS:
                env = lib.marker_env(m, form)
                with self.subTest(marker=m, form=form):
                    code, text, (inst, _) = self._add(env, pty=True,
                                                      trust=True)
                    code2, text2, (_, enabled) = self._enable(
                        env, pty=True, trust=True)
                    if lib.is_agent_form(form):
                        self.assertEqual((code, code2), (2, 2), text + text2)
                        self.assertIn("%s is set" % m, text)
                        self.assertIn("%s is set" % m, text2)
                        self.assertFalse(inst, "installed")
                        self.assertFalse(enabled, "enabled")
                    else:
                        self.assertEqual((code, code2), (0, 0), text + text2)
                        self.assertTrue(inst)
                        self.assertTrue(enabled)

    def test_terminal_only_no_override(self):
        # no marker, real terminals, no PM_PLUGIN_TRUST: the user
        code, text, (inst, _) = self._add({}, pty=True)
        self.assertEqual(code, 0, text)
        self.assertTrue(inst)
        code, text, (inst, _) = self._add({"CODEX_THREAD_ID": "t"}, pty=True)
        self.assertEqual(code, 2, text)
        self.assertFalse(inst)

    def test_no_terminal_no_override_refused(self):
        code, text, (inst, _) = self._add({})
        self.assertEqual(code, 2)
        self.assertIn("stdin and stdout are not a terminal", text)
        self.assertFalse(inst)
        code, text, (inst, _) = self._add({}, tty=True)
        self.assertEqual(code, 2)
        self.assertIn("stdout is not a terminal", text)

    def test_combined_markers(self):
        env = {m: "" for m in lib.MARKERS}
        env["ANTIGRAVITY_AGENT"] = "1"
        env["CODEX_THREAD_ID"] = lib.REAL_VALUE["CODEX_THREAD_ID"]
        code, text, (inst, _) = self._add(env, pty=True, trust=True)
        self.assertEqual(code, 2)
        self.assertIn("ANTIGRAVITY_AGENT is set", text)  # first in the list
        self.assertFalse(inst)
        code, text, (inst, _) = self._add({m: "" for m in lib.MARKERS},
                                          pty=True, trust=True)
        self.assertEqual(code, 0, text)

    def test_hooks_add_each_marker(self):
        code, out, err = W.run14(["plugin", "enable", "hooks-bridge"],
                                 trust=True)
        self.assertEqual(code, 0, out + err)
        hooks = os.path.join(W.tmp, "hooks.json")
        with open(hooks, "w") as f:
            json.dump({"hooks": {"PreMerge": [{"hooks": [
                {"type": "command", "command": "true"}]}]}}, f)
        try:
            for m in lib.MARKERS:
                for form in ("real", "zero", "empty"):
                    with self.subTest(marker=m, form=form):
                        code, out, err = W.run14(
                            ["hooks", "add", hooks],
                            markers=lib.marker_env(m, form), pty=True,
                            trust=True)
                        if lib.is_agent_form(form):
                            self.assertEqual(code, 2, out + err)
                            self.assertIn("%s is set" % m, out + err)
                        else:
                            self.assertEqual(code, 0, out + err)
                            W.run14(["hooks", "remove", hooks], trust=True,
                                    record=False)
            listed = W.run14(["--json", "hooks", "list"], record=False)[1]
            self.assertEqual(json.loads(listed)["files"], [])
        finally:
            W.run14(["plugin", "disable", "hooks-bridge"], record=False)


class ChildEnv(unittest.TestCase):
    """Processes pm starts (squad leads, worker runs, the request
    assistant) drop every host marker and carry PM_AGENT=1."""

    def test_lead_env_and_assistant_env(self):
        from pmtool import assistant, squad_runtime
        base = {"PATH": "/usr/bin", "HOME": "/tmp/h",
                "ANTHROPIC_API_KEY": "keep-me"}
        base.update(lib.REAL_VALUE)
        base.update(lib.LOOKALIKES)
        env, overrides, dropped = squad_runtime.lead_env(base)
        self.assertEqual(env["PM_AGENT"], "1")
        self.assertEqual(env["ANTHROPIC_API_KEY"], "keep-me")
        for name in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID",
                     "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
                     "ANTIGRAVITY_CONVERSATION_ID",
                     "ANTIGRAVITY_APP_DATA_DIR", "CODEX_SESSION_ID",
                     "CODEX_TOOL_CALL_ID"):
            self.assertNotIn(name, env)
            self.assertIn(name, dropped)
        # Codex's sandbox flag is not a session variable: kept (noted)
        self.assertEqual(env.get("CODEX_SANDBOX"), "seatbelt")
        old = dict(os.environ)
        try:
            os.environ.update(lib.REAL_VALUE)
            os.environ.update({"PM_DB": W.db, "PM_HOME": W.home})
            aenv = assistant.env_for(W.db)
        finally:
            os.environ.clear()
            os.environ.update(old)
        for m in ("CLAUDECODE", "ANTIGRAVITY_AGENT", "CODEX_THREAD_ID"):
            self.assertNotIn(m, aenv)
        self.assertEqual(aenv["PM_AGENT"], "1")

    def test_markers_agree(self):
        # the two checks read the same names
        from pmtool import plugin_trust, text_mask
        self.assertEqual(set(plugin_trust.HOST_AGENT_ENVS) |
                         {plugin_trust.AGENT_ENV}, set(lib.MARKERS))
        old = dict(os.environ)
        try:
            for m in lib.MARKERS:
                for form, value in lib.FORMS.items():
                    for k in lib.MARKERS:
                        os.environ.pop(k, None)
                    v = lib.marker_env(m, form)[m]
                    if v is not None:
                        os.environ[m] = v
                    with self.subTest(marker=m, form=form):
                        self.assertEqual(text_mask.agent_env(),
                                         lib.is_agent_form(form))
                        why = plugin_trust.trust_problem() or ""
                        self.assertEqual(("%s is set" % m) in why,
                                         lib.is_agent_form(form))
        finally:
            os.environ.clear()
            os.environ.update(old)


if __name__ == "__main__":
    unittest.main()
