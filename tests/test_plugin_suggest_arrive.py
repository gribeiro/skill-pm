"""A plugin built from a plugin suggestion arrives disabled
(``pmtool/plugin_suggest_arrive.py``; docs/spikes/plugin-suggestions.md,
sections 7, 9 and 12).

End to end in a temp project: a planted repetition, its suggestion,
Create, a branch adding ``.pm/plugins/<name>/``, ``pm merge``, the
``arrived`` event, ``pm plugin list`` showing it ``available``. The
merge never imports anything from the plugin's folder (its ``plugin.py``
leaves a marker file when imported, and the marker only appears once the
user has enabled it and runs its command), writes no ``plugins.*`` pref,
and an agent (``PM_AGENT``, ``CLAUDECODE``) is refused ``pm plugin
enable`` and ``pm prefs set plugins.*`` while the user is not. Also: a
merge without the manifest warns and does not fail, a task not built from
a suggestion is left alone, a merge train records the arrival too, a
merge into a squad branch records nothing, a second merge of the same
folder records nothing new, the digest equals what ``pm plugin enable``
pins, a kind the detectors never offer (a test runner) is not treated
specially, and the route and Settings block that read the arrivals."""

import json
import os
import sys
import textwrap
from unittest import mock

from pmtool import db, plugin_suggest as ps, plugin_suggest_answers as psa, \
    plugin_suggest_arrive as arrive
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import state as state_mod
from tests.test_cli import CLITestCase, git
from tests.test_plugin_suggest import TAKEN, done_when_history
from tests.test_plugin_suggest_answers import NOW, SHOTS, as_user
from tests.test_server import ServerTestCase

NAME = "shots-check"
SLUG = "plugin-shots-check"
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "pmtool", "static")

# The fixture plugin: importing plugin.py leaves a marker, so any import
# of it (a mount, a scan that imports) shows.
PLUGIN_PY = textwrap.dedent("""\
    import os
    with open(os.environ["ARRIVE_MARKER"], "a") as f:
        f.write("imported\\n")


    def setup(api):
        def run(ctx, args):
            return {"ran": True}, "shots-check ran"
        api.command("shots-check", run, "check shots (test plugin)")
    """)


def manifest(name=NAME, **extra):
    m = {"manifest": 1, "name": name, "version": "1.2.0",
         "description": "test plugin built from a suggestion", "pm": ">=0.1",
         "api": 1, "entry": "plugin.py",
         "provides": {"commands": [name]}}
    m.update(extra)
    return json.dumps(m, indent=2)


class ArriveCase(CLITestCase):
    def setUp(self):
        super().setUp()
        kernel_mod.reset()
        self.addCleanup(kernel_mod.reset)
        self.addCleanup(self._drop_modules)
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        self.marker = os.path.join(self.tmp, "imported.txt")
        env = mock.patch.dict(os.environ, {
            "HOME": home, "PM_HOME": os.path.join(self.tmp, "pmhome"),
            "ARRIVE_MARKER": self.marker})
        env.start()
        self.addCleanup(env.stop)
        user = as_user()
        user.start()
        self.addCleanup(user.stop)
        for k in ("PM_NO_PLUGINS", "PM_PLUGIN_TRUST"):
            os.environ.pop(k, None)
        for p in (mock.patch.object(ps, "_clock", return_value=NOW),
                  mock.patch.object(ps, "installed_names",
                                    return_value=set(TAKEN))):
            p.start()
            self.addCleanup(p.stop)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        done_when_history(self.conn)
        self.repo = self.make_repo("p")
        self.G = ("-p", "p", "--repo", self.repo)
        self.ok(*self.G, "project", "set", "--base", "main")

    @staticmethod
    def _drop_modules():
        for k in [k for k in sys.modules if k.startswith("pm_plugin_")]:
            sys.modules.pop(k, None)

    # ------------------------------------------------------------ helpers

    def create(self, sid=SHOTS):
        out = psa.answer(self.conn, "p", sid, "create", "you")
        return out["made"]["slug"]

    def branch(self, slug, files, squad=None):
        """``slug`` in progress on ``pm/<slug>``, whose branch commits
        ``files`` ({path: text})."""
        if squad:
            self.ok(*self.G, "task", "update", slug, "--squad", squad)
        self.ok(*self.G, "task", "move", slug, "in_progress", "--branch",
                "pm/" + slug, "--owner", "worker")
        wt = os.path.join(self.tmp, "wt-" + slug)
        git(self.repo, "worktree", "add", "-q", wt, "-b", "pm/" + slug,
            "main")
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(wt, rel)), exist_ok=True)
            with open(os.path.join(wt, rel), "w") as f:
                f.write(text)
            git(wt, "add", "-f", rel)
        git(wt, "commit", "-q", "-m", "build " + slug)
        return wt

    def plugin_files(self, name=NAME, **extra):
        base = ".pm/plugins/%s/" % name
        return {base + "pm-plugin.json": manifest(name, **extra),
                base + "plugin.py": PLUGIN_PY,
                base + "README.md": "Read me before enabling.\n",
                base + "lib/helper.py": "X = 1\n",
                base + ".notes": "a dotfile the digest skips\n",
                base + "__pycache__/plugin.cpython-39.pyc": "cache\n"}

    def prefs(self):
        return [tuple(r) for r in self.conn.execute(
            "SELECT * FROM prefs ORDER BY 1, 2, 3")]

    def plugin_prefs(self):
        return [r for r in self.prefs() if any(
            isinstance(x, str) and x.startswith("plugins.") for x in r)]

    def arrivals(self):
        return [json.loads(r[0]) for r in self.conn.execute(
            "SELECT data FROM events WHERE project = 'p' AND kind = ?"
            " ORDER BY id", (ps.EVENT,)) if json.loads(r[0])["action"]
            == "arrived"]

    def plugin_row(self, name=NAME):
        rows = self.j(*self.G, "plugin", "list", "--all")["plugins"]
        return [r for r in rows if r["name"] == name]

    def imported(self):
        return os.path.exists(self.marker) or \
            kernel_mod.module_name(NAME) in sys.modules


class EndToEnd(ArriveCase):
    def test_suggestion_to_disabled_plugin_the_user_enables(self):
        # 1. The planted repetition is suggested; Create files the task.
        ids = [s["id"] for s in ps.suggest(self.conn, "p")["suggestions"]]
        self.assertIn(SHOTS, ids)
        self.assertEqual(self.create(), SLUG)
        # 2. The worker's branch adds the plugin folder.
        self.branch(SLUG, self.plugin_files())
        self.assertEqual(self.plugin_row(), [])  # not on main yet
        prefs_before = self.prefs()
        # 3. pm merge records the arrival and nothing else.
        d = self.j(*self.G, "merge", SLUG, "--no-tests")
        res = d["plugin_arrived"]
        self.assertEqual((res["action"], res["plugin"], res["id"],
                          res["warn"]), ("arrived", NAME, SHOTS, False))
        folder = os.path.join(self.repo, ".pm", "plugins", NAME)
        self.assertEqual(self.arrivals(), [{
            "action": "arrived", "id": SHOTS, "plugin": NAME,
            "version": "1.2.0", "digest": state_mod.digest(folder),
            "task": SLUG}])
        self.assertFalse(self.imported(), "pm merge imported the plugin")
        self.assertEqual(self.prefs(), prefs_before)
        self.assertEqual(self.plugin_prefs(), [])
        # 4. It is installed, origin project, and off.
        row, = self.plugin_row()
        self.assertEqual((row["origin"], row["enabled"], row["status"]),
                         ("project", False, "available"))
        self.assertFalse(self.imported(), "pm plugin list imported it")
        # 5. The suggestion's state says it arrived, not enabled.
        a, = [s["answer"] for s in ps.suggest(self.conn, "p")["answered"]
              if s["id"] == SHOTS]
        self.assertEqual(a["arrived"]["task"], SLUG)
        self.assertIsNone(a["arrived"]["enabled"])
        text = ps.fmt_text(ps.suggest(self.conn, "p"), user=True)
        self.assertIn("arrived (not enabled until you run pm plugin enable "
                      "shots-check)", text)
        listed, = arrive.arrived_list(self.conn, "p")
        self.assertEqual((listed["plugin"], listed["task"], listed["enabled"]),
                         (NAME, SLUG, None))
        # 6. An agent is refused, even with PM_PLUGIN_TRUST=1.
        for marker in ("PM_AGENT", "CLAUDECODE"):
            with mock.patch.dict(os.environ, {marker: "1",
                                              "PM_PLUGIN_TRUST": "1"}):
                out, err = self.pm_fail(*self.G, "plugin", "enable", NAME)
                self.assertIn("only you can do it", err)
                self.assertIn("%s is set" % marker, err)
                out, err = self.pm_fail(*self.G, "prefs", "set",
                                        "plugins.enabled", "{}")
                self.assertIn("plugins.", err)
        self.assertEqual(self.plugin_prefs(), [])
        self.assertEqual(self.plugin_row()[0]["status"], "available")
        self.assertFalse(self.imported())
        # 7. The user enables it (a temp DB: PM_PLUGIN_TRUST=1 stands in
        # for the terminal); only then does its code run.
        with mock.patch.dict(os.environ, {"PM_PLUGIN_TRUST": "1"}):
            e = self.j(*self.G, "plugin", "enable", NAME)
        self.assertEqual((e["origin"], e["enabled"]), ("project", [NAME]))
        rec = state_mod.read_conn(self.conn).enabled[NAME]
        self.assertEqual((rec["origin"], rec["digest"]),
                         ("project", self.arrivals()[0]["digest"]))
        self.assertFalse(self.imported(), "enabling alone imported it")
        os.chdir(self.repo)
        self.assertIn("shots-check ran", self.ok("-p", "p", NAME))
        self.assertTrue(os.path.exists(self.marker))  # the marker works
        # 8. And the suggestion's state says so.
        a, = [s["answer"] for s in ps.suggest(self.conn, "p")["answered"]
              if s["id"] == SHOTS]
        self.assertEqual(a["arrived"]["enabled"]["at"], rec["enabled_at"])
        self.assertIn("arrived, enabled on %s" % ps._day(rec["enabled_at"]),
                      ps.fmt_text(ps.suggest(self.conn, "p"), user=True))
        self.assertIsNotNone(arrive.arrived_list(self.conn, "p")[0]
                             ["enabled"])

    def test_text_output_says_what_arrived_and_how_to_read_it(self):
        self.create()
        self.branch(SLUG, self.plugin_files())
        out = self.ok(*self.G, "merge", SLUG, "--no-tests")
        self.assertIn(
            "plugin shots-check 1.2.0 arrived from plugin suggestion %s; it "
            "is not enabled: the user reads .pm/plugins/shots-check/ and "
            "runs pm plugin enable shots-check in a terminal in the "
            "repository" % SHOTS, out)
        self.assertNotIn("warning:", out)

    def test_a_second_merge_of_the_same_folder_records_nothing_new(self):
        self.create()
        self.branch(SLUG, self.plugin_files())
        d = self.j(*self.G, "merge", SLUG, "--no-tests")
        t = db.get_task(self.conn, "p", SLUG)
        again = arrive.after_merge(self.conn, "p", t, d["merge_sha"],
                                   self.repo)
        self.assertEqual(again["action"], "known")
        self.assertEqual(len(self.arrivals()), 1)

    def test_the_feed_sentence_waits_for_the_event(self):
        with open(os.path.join(STATIC, "plugin-suggest-feed.js")) as f:
            js = f.read()
        self.assertIn('if (d.action === "arrived") return ["The plugin " + '
                      '(d.plugin || "?") + " arrived; it is not enabled"];',
                      js)


class ArrivedName(ArriveCase):
    # Found proving the feature on this project's history: once the folder
    # arrived its name is taken, and the Answered line said NAME-2.
    def test_the_arrived_line_names_the_plugin_that_arrived(self):
        self.create()
        self.branch(SLUG, self.plugin_files())
        self.j(*self.G, "merge", SLUG, "--no-tests")
        with mock.patch.object(ps, "installed_names",
                               return_value=set(TAKEN) | {NAME}):
            data = ps.suggest(self.conn, "p", repo=self.repo)
        s, = [s for s in data["answered"] if s["id"] == SHOTS]
        self.assertEqual(s["plugin"], NAME)
        self.assertIn("pm plugin enable %s)" % NAME,
                      ps.fmt_text(data, user=True))


class NotFound(ArriveCase):
    def test_merge_without_the_manifest_warns_and_merges(self):
        self.create()
        self.branch(SLUG, {"docs/notes.md": "no plugin here\n"})
        rc, out, err = self.run_pm(*self.G, "merge", SLUG, "--no-tests")
        self.assertEqual(rc, 0, err)
        self.assertIn(
            "warning: task %s was built from plugin suggestion %s but no "
            ".pm/plugins/shots-check/pm-plugin.json is in the merge"
            % (SLUG, SHOTS), out)
        self.assertEqual(db.get_task(self.conn, "p", SLUG)["status"], "done")
        self.assertEqual(self.arrivals(), [])

    def test_a_task_not_built_from_a_suggestion_is_left_alone(self):
        self.ok(*self.G, "task", "add", "plain", "Plain task")
        self.branch("plain", self.plugin_files("other-thing"))
        d = self.j(*self.G, "merge", "plain", "--no-tests")
        self.assertNotIn("plugin_arrived", d)
        self.assertEqual(self.arrivals(), [])
        self.assertEqual(self.plugin_row("other-thing")[0]["status"],
                         "available")
        self.assertFalse(os.path.exists(self.marker))

    def test_a_broken_manifest_still_arrives_disabled(self):
        self.create()
        files = self.plugin_files()
        files[".pm/plugins/%s/pm-plugin.json" % NAME] = "{not json"
        self.branch(SLUG, files)
        out = self.ok(*self.G, "merge", SLUG, "--no-tests")
        self.assertIn("(its pm-plugin.json is not valid JSON)", out)
        arr, = self.arrivals()
        self.assertIsNone(arr["version"])
        self.assertFalse(self.imported())


class Paths(ArriveCase):
    def test_a_merge_train_records_the_arrival(self):
        self.create()
        self.branch(SLUG, self.plugin_files())
        self.ok(*self.G, "task", "add", "other", "Other task")
        self.branch("other", {"other.txt": "x\n"})
        d = self.j(*self.G, "merge", SLUG, "other", "--no-tests")
        self.assertEqual(sorted(m["slug"] for m in d["merged"]),
                         ["other", SLUG])
        self.assertEqual([a["task"] for a in self.arrivals()], [SLUG])
        self.assertFalse(self.imported())
        self.assertEqual(self.plugin_prefs(), [])

    def test_a_merge_into_a_squad_branch_records_nothing(self):
        self.ok(*self.G, "squad", "add", "plug", "--scope", ".pm/**")
        self.create()
        self.branch(SLUG, self.plugin_files(), squad="plug")
        out = self.ok(*self.G, "merge", SLUG, "--into", "squad/plug",
                      "--no-tests")
        self.assertIn("plugin shots-check (plugin suggestion %s) is on "
                      "squad/plug, not on the base branch" % SHOTS, out)
        self.assertEqual(self.arrivals(), [])

    def test_a_kind_never_offered_is_not_treated_specially(self):
        # The detectors offer command, check, panel and page, never a
        # test or model runner (no call site in pm); a plugin of that kind
        # built on a suggestion's task arrives exactly like any other.
        self.assertEqual(ps.KINDS, ("command", "check", "panel", "page"))
        self.create()
        self.branch(SLUG, self.plugin_files(provides={
            "commands": [NAME], "test_runners": ["shots"]}))
        d = self.j(*self.G, "merge", SLUG, "--no-tests")
        self.assertEqual(d["plugin_arrived"]["action"], "arrived")
        self.assertEqual(self.plugin_row()[0]["status"], "available")
        self.assertFalse(self.imported())


class Digest(ArriveCase):
    def commit_tree(self, files, links=()):
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.repo, rel)),
                        exist_ok=True)
            with open(os.path.join(self.repo, rel), "w") as f:
                f.write(text)
            git(self.repo, "add", "-f", rel)
        for rel, target in links:
            os.symlink(target, os.path.join(self.repo, rel))
            git(self.repo, "add", "-f", rel)
        git(self.repo, "commit", "-q", "-m", "tree")
        return git(self.repo, "rev-parse", "HEAD")

    def test_equals_the_digest_enable_pins(self):
        sha = self.commit_tree(self.plugin_files())
        tree = arrive.read_tree(self.repo, sha, NAME)
        folder = os.path.join(self.repo, ".pm", "plugins", NAME)
        self.assertEqual(tree["digest"], state_mod.digest(folder))
        self.assertIsNone(tree["why"])
        self.assertEqual(json.loads(tree["manifest"])["name"], NAME)

    def test_a_symlink_gives_no_digest(self):
        sha = self.commit_tree(self.plugin_files(), links=[
            (".pm/plugins/%s/link.py" % NAME, "plugin.py")])
        tree = arrive.read_tree(self.repo, sha, NAME)
        self.assertIsNone(tree["digest"])
        self.assertIn("symlink", tree["why"])
        self.assertIsNotNone(tree["manifest"])

    def test_nothing_there(self):
        sha = git(self.repo, "rev-parse", "HEAD")
        tree = arrive.read_tree(self.repo, sha, NAME)
        self.assertIsNone(tree["manifest"])

    def test_only_a_plugin_name_reaches_git(self):
        t = {"id": "p--x", "slug": "plugin-../../etc"}
        self.assertIsNone(arrive.plugin_of(self.conn, "p", SHOTS, t["slug"]))


class Route(ServerTestCase):
    def setUp(self):
        super().setUp()
        os.environ.pop("PM_NO_PLUGINS", None)
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        done_when_history(self.conn, "alpha")

    def test_arrived_list(self):
        self.assertEqual(self.get("/api/plugin-suggestions/alpha/arrived"),
                         {"project": "alpha", "plugins": []})
        for data in ({"action": "create", "id": SHOTS, "plugin": NAME,
                      "kind": "check", "detector": "named_script",
                      "task": SLUG, "by": "you"},
                     {"action": "arrived", "id": SHOTS, "plugin": NAME,
                      "version": "1.2.0", "digest": "sha256:00",
                      "task": SLUG}):
            db.log_event(self.conn, "alpha", ps.EVENT, None, data)
        got = self.get("/api/plugin-suggestions/alpha/arrived")["plugins"]
        self.assertEqual(len(got), 1)
        self.assertEqual({k: got[0][k] for k in (
            "id", "plugin", "task", "version", "kind", "enabled")},
            {"id": SHOTS, "plugin": NAME, "task": SLUG, "version": "1.2.0",
             "kind": "check", "enabled": None})
        # An Undo of the Create drops it.
        db.log_event(self.conn, "alpha", ps.EVENT, None,
                     {"action": "undo", "id": SHOTS})
        self.assertEqual(self.get("/api/plugin-suggestions/alpha/arrived")
                         ["plugins"], [])
        self.get("/api/plugin-suggestions/nope/arrived", status=404)


class SettingsBlock(CLITestCase):
    def test_words_and_no_switch(self):
        with open(os.path.join(STATIC, "plugins-suggested.js")) as f:
            js = f.read()
        self.assertLessEqual(len(js.splitlines()), 400)
        for words in ("Built from a suggestion, not enabled yet",
                      '"pm plugin enable " + p.plugin',
                      "/api/plugin-suggestions/",
                      "The suggestion's evidence"):
            self.assertIn(words, js)
        # Nothing on the board turns it on: no PUT, no checkbox.
        self.assertNotIn("PUT", js)
        self.assertNotIn("checkbox", js)
        self.assertTrue(js.rstrip().endswith(
            'feature({ name: "plugins-suggested", order: 902 });'))

