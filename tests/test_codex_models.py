"""``pm model discover codex`` (pmtool/codex_models.py,
pmtool/model_discover_cli.py; build task 9 of
docs/spikes/mixed-model-routing.md, section 2.1): Codex says which models
to register, registering never changes a model the user has, a model is
unverified until a run on it exits 0, and the host trial registers by
discovery instead of a hard-coded model id.

Every ``codex`` here is a fake (``PM_CODEX_BIN``, or a stub first on PATH
for the host trial): no real codex, claude or provider, no network. The
catalog fixture keeps the shape of ``codex debug models`` with invented
text beyond slugs and display names. Every process a fake starts is
checked gone at the end of its test.
"""

import json
import os
import signal
import sqlite3
import sys
import unittest
from unittest import mock

from pmtool import codex_models, db
from tests.test_codex_preflight import gone
from tests.test_host_trial import CATALOG, TrialCase, _stub
from tests.test_worker_runtime import WorkerCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FAKE_CODEX = r'''#!%(python)s
"""Fake codex: `--version`, `login status`, `debug models [--bundled]`
per $FAKE_DEBUG, `exec` per $FAKE_EXEC. Records each call."""
import json, os, sys, time

calls = os.environ.get("FAKE_CALLS")
if calls:
    with open(calls, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
args = sys.argv[1:]
if args == ["--version"]:
    print("codex-cli 0.172.0")
    sys.exit(0)
if args[:2] == ["login", "status"]:
    sys.exit(0)
if args[:2] == ["debug", "models"]:
    mode = os.environ.get("FAKE_DEBUG", "ok")
    bundled = args[2:] == ["--bundled"]
    if mode == "none":
        sys.stderr.write("error: unrecognized subcommand 'debug'\n")
        sys.exit(2)
    if mode == "fail-refresh" and not bundled:
        sys.stderr.write("error: could not refresh the catalog\n")
        sys.exit(1)
    if mode == "sleep":
        with open(os.environ["FAKE_PIDS"], "a") as f:
            f.write("%%d\n" %% os.getpid())
        end = time.monotonic() + 30
        while time.monotonic() < end:
            time.sleep(0.05)
        sys.exit(0)
    if mode.startswith("text:"):
        sys.stdout.write(mode[5:])
        sys.exit(0)
    with open(os.environ["FAKE_CATALOG"]) as f:
        sys.stdout.write(f.read())
    sys.exit(0)
sys.stdin.read()
print(json.dumps({"type": "turn.completed"}))
sys.exit(int(os.environ.get("FAKE_EXEC_RC", "0")))
'''

SHOWN = ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra",
         "fixture bad slug!"]


def raw_row(dbfile, name):
    """Model ``name``'s row as stored, every column."""
    conn = sqlite3.connect(dbfile)
    try:
        return conn.execute("SELECT * FROM models WHERE name = ?",
                            (name,)).fetchone()
    finally:
        conn.close()


class FakeCodexMixin:
    def make_codex(self):
        bindir = os.path.join(self.tmp, "codex-bin")
        os.makedirs(bindir, exist_ok=True)
        self.codex = os.path.join(bindir, "codex")
        with open(self.codex, "w") as f:
            f.write(FAKE_CODEX % {"python": sys.executable})
        os.chmod(self.codex, 0o755)
        self.calls = os.path.join(self.tmp, "codex-calls.jsonl")
        self.pidfile = os.path.join(self.tmp, "codex-pids.txt")
        env = mock.patch.dict(os.environ, {
            "PM_CODEX_BIN": self.codex, "FAKE_CALLS": self.calls,
            "FAKE_PIDS": self.pidfile, "FAKE_CATALOG": CATALOG,
            "FAKE_DEBUG": "ok"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.assert_nothing_left)

    def codex_calls(self):
        try:
            with open(self.calls) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def assert_nothing_left(self):
        try:
            with open(self.pidfile) as f:
                pids = [int(x) for x in f.read().split()]
        except OSError:
            pids = []
        for pid in pids:
            if not gone(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
                self.fail("process %d outlived its test" % pid)


class ParseTest(unittest.TestCase):
    def test_the_fixture_in_codexs_order(self):
        with open(CATALOG) as f:
            models = codex_models.parse(f.read())
        self.assertEqual([m["slug"] for m in models], [
            "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra",
            "fixture bad slug!", "codex-auto-review"])
        self.assertEqual(models[0], {
            "slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol",
            "priority": 1, "visibility": "list"})
        # Unknown fields are not carried.
        self.assertNotIn("fixture_only_field", models[2])

    def test_odd_output_is_no_list(self):
        for text in ("", "not json", "[]", "{}", '{"models": {}}',
                     '{"models": []}', '{"models": [1, "x", null]}',
                     '{"models": [{"slug": 7}, {"name": "a"}]}',
                     '{"models": [{"slug": "  "}]}', "null", None,
                     '{"models": "gpt-6.2-sol"}'):
            with self.subTest(text=text):
                self.assertIsNone(codex_models.parse(text))

    def test_odd_fields_are_tolerated(self):
        models = codex_models.parse(json.dumps({"models": [
            {"slug": "b", "priority": "high", "visibility": 3,
             "display_name": {"x": 1}},
            {"slug": "a", "priority": 2, "display_name":
             "A\u202e\nname " + "x" * 100},
            {"slug": "b", "priority": 0}]}))
        self.assertEqual([m["slug"] for m in models], ["a", "b"])
        self.assertEqual(models[1], {"slug": "b", "display_name": None,
                                     "priority": None, "visibility": None})
        self.assertTrue(models[0]["display_name"].startswith("A name x"))
        self.assertLessEqual(len(models[0]["display_name"]),
                             codex_models.DISPLAY_CAP)


class DiscoverCase(FakeCodexMixin, WorkerCase):
    def setUp(self):
        super().setUp()
        self.make_codex()

    def discover(self, *extra, rc=0):
        code, out, err = self.run_pm(*self.P, "model", "discover", "codex",
                                     *extra)
        self.assertEqual(code, rc, out + err)
        self.assertNotIn("Traceback", err)
        return out


class ListTest(DiscoverCase):
    def test_new_registered_taken_invalid_missing(self):
        # Mine on codex with an id Codex lacks, a codex model registered by
        # hand under another name, a name Codex uses taken by another model.
        self.pm("model", "add", "trial-cli", "--provider", "openai",
                "--model-id", "gpt-5-codex", "--runner", "codex")
        self.pm("model", "add", "astra-by-hand", "--preset", "codex",
                "--model-id", "gpt-6.2-astra")
        self.pm("model", "add", "gpt-6.1-terra", "--provider", "anthropic",
                "--model-id", "x")
        out = self.discover()
        lines = out.splitlines()
        self.assertEqual(lines[0], "Codex 0.172.0 (%s), catalog refreshed "
                         "for your login: 4 models" % self.codex)
        rows = [" ".join(x.split()) for x in lines[1:]]
        self.assertEqual(rows, [
            "gpt-6.2-sol GPT-6.2-Sol new",
            "gpt-6.2-astra GPT-6.2-Astra registered as astra-by-hand",
            "gpt-6.1-terra GPT-6.1 Terra exists, not changed: the name "
            "gpt-6.1-terra is another model's",
            "fixture bad slug! Fixture Bad Slug can't register: not a model "
            "name (1-64 letters, digits, '.', '_', ':' or '-')",
            "trial-cli (yours) model id gpt-5-codex: not in Codex's catalog",
            "Register the new ones: pm model discover codex --register"])
        # Listing changes nothing and starts no session.
        self.assertNotIn("gpt-6.2-sol",
                         [m["name"] for m in self.pj("model", "list")
                          ["models"]])
        self.assertEqual(self.codex_calls(), [["--version"],
                                              ["debug", "models"]])

    def test_json_shape(self):
        self.pm("model", "add", "trial-cli", "--provider", "openai",
                "--model-id", "gpt-5-codex", "--runner", "codex")
        d = self.pj("model", "discover", "codex")
        self.assertEqual(set(d), {"codex", "version", "source", "models",
                                  "registered", "missing"})
        self.assertEqual((d["codex"], d["version"], d["source"]),
                         (self.codex, "0.172.0", "refreshed"))
        self.assertEqual([m["slug"] for m in d["models"]], SHOWN)
        self.assertEqual(d["models"][0], {
            "slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol",
            "priority": 1, "visibility": "list", "state": "new",
            "name": "gpt-6.2-sol"})
        self.assertEqual(d["models"][3]["state"], "invalid")
        self.assertIsNone(d["models"][3]["name"])
        self.assertEqual(d["registered"], [])
        self.assertEqual(d["missing"], [{"name": "trial-cli",
                                         "model_id": "gpt-5-codex"}])

    def test_all_adds_the_hidden_ones(self):
        d = self.pj("model", "discover", "codex", "--all")
        self.assertEqual([m["slug"] for m in d["models"]],
                         SHOWN + ["codex-auto-review"])
        self.assertEqual(d["models"][-1]["visibility"], "hide")

    def test_falls_back_to_the_bundled_catalog_and_says_so(self):
        os.environ["FAKE_DEBUG"] = "fail-refresh"
        out = self.discover()
        self.assertIn("from the catalog shipped with codex 0.172.0: it may "
                      "list models your account can't use (`codex debug "
                      "models` exited 1): 4 models", out.splitlines()[0])
        self.assertEqual(self.codex_calls()[1:], [
            ["debug", "models"], ["debug", "models", "--bundled"]])
        d = self.pj("model", "discover", "codex", "--register")
        self.assertEqual(d["source"], "bundled")
        m = self.pj("model", "show", "gpt-6.2-sol")
        self.assertEqual(m["options"]["discovered"]["from"],
                         "codex debug models --bundled")

    def test_no_debug_command_registers_nothing(self):
        before = self.pj("model", "list")["models"]
        for mode in ("none", "text:not a catalog", "text:{\"models\": 3}"):
            os.environ["FAKE_DEBUG"] = mode
            with self.subTest(mode=mode):
                out = self.discover("--register", rc=1)
                self.assertIn("Codex did not give a model list", out)
                self.assertIn("nothing registered", out)
                rc, out, err = self.run_pm(*self.P, "--json", "model",
                                           "discover", "codex", "--register")
                d = json.loads(out)
                self.assertEqual((rc, d["error"], d["registered"],
                                  d["models"], d["source"]),
                                 (1, "Codex did not give a model list", [],
                                  [], None))
        self.assertEqual(self.pj("model", "list")["models"], before)
        self.assertNotIn(["exec"], [c[:1] for c in self.codex_calls()])

    def test_no_codex_program(self):
        os.environ["PM_CODEX_BIN"] = os.path.join(self.tmp, "no-codex")
        out = self.discover(rc=1)
        self.assertIn("the codex program is not on PATH", out)

    def test_a_catalog_that_does_not_answer_is_killed(self):
        os.environ["FAKE_DEBUG"] = "sleep"
        with mock.patch.object(codex_models, "TIMEOUT", 1):
            out = self.discover(rc=1)
        self.assertIn("did not end within 1 seconds", out)
        # assert_nothing_left (cleanup) checks both sleepers are gone.
        self.assertEqual(len(open(self.pidfile).read().split()), 2)


class RegisterTest(DiscoverCase):
    def test_every_field_of_a_registered_model(self):
        out = self.discover("--register")
        self.assertEqual(out.splitlines()[-1],
                         "registered gpt-6.2-sol, gpt-6.2-astra, "
                         "gpt-6.1-terra (runner codex, sandbox none, "
                         "unverified)")
        m = self.pj("model", "show", "gpt-6.2-sol")
        self.assertEqual((m["provider"], m["runner"], m["model_id"],
                          m["base_url"], m["api_key_env"], m["has_key"],
                          m["enabled"]),
                         ("openai", "codex", "gpt-6.2-sol", "", "", False,
                          True))
        d = m["options"].pop("discovered")
        self.assertEqual(m["options"], {"host_alias": {"codex":
                                                       "gpt-6.2-sol"},
                                        "sandbox": "none"})
        self.assertEqual(set(d), {"from", "codex", "at", "display_name",
                                  "verified"})
        self.assertEqual((d["from"], d["codex"], d["display_name"],
                          d["verified"]),
                         ("codex debug models", "0.172.0", "GPT-6.2-Sol",
                          False))
        self.assertRegex(d["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotIn("price", m["options"])
        # The hidden one and the invalid one are not registered.
        names = [x["name"] for x in self.pj("model", "list")["models"]]
        self.assertNotIn("codex-auto-review", names)
        self.assertNotIn("fixture bad slug!", names)
        show = self.pm("model", "show", "gpt-6.2-sol")
        self.assertIn("  unverified: from Codex's catalog, no run yet\n",
                      show)
        listing = [x for x in self.pm("model", "list").splitlines()
                   if x.startswith("gpt-6.2-sol ")]
        self.assertTrue(listing[0].endswith(
            "  unverified: from Codex's catalog, no run yet"), listing)

    def test_no_model_the_user_has_changes(self):
        # Same name, registered by hand; same id under another name; and
        # a model registered by an earlier discovery, then edited.
        self.pm("model", "add", "gpt-6.2-sol", "--provider", "openai",
                "--model-id", "my-own-id", "--runner", "codex",
                "--option", "sandbox=workspace-write")
        self.pm("model", "add", "astra", "--preset", "codex", "--model-id",
                "gpt-6.2-astra", "--option", "max_minutes=30")
        self.pm("model", "disable", "astra")
        names = ("gpt-6.2-sol", "astra", "opus", "sonnet", "haiku")
        before = {n: raw_row(self.dbfile, n) for n in names}
        d = self.pj("model", "discover", "codex", "--register")
        self.assertEqual(d["registered"], ["gpt-6.1-terra"])
        states = {m["slug"]: (m["state"], m["name"]) for m in d["models"]}
        self.assertEqual(states["gpt-6.2-sol"], ("taken", "gpt-6.2-sol"))
        self.assertEqual(states["gpt-6.2-astra"], ("registered", "astra"))
        self.assertEqual(d["missing"], [{"name": "gpt-6.2-sol",
                                         "model_id": "my-own-id"}])
        for n in names:
            self.assertEqual(raw_row(self.dbfile, n), before[n], n)
        # Run again: what it registered, since edited, stays as it is.
        self.pm("model", "update", "gpt-6.1-terra", "--option",
                "max_minutes=10")
        terra = raw_row(self.dbfile, "gpt-6.1-terra")
        adds = len(self.events("model_add"))
        updates = len(self.events("model_update"))
        d = self.pj("model", "discover", "codex", "--register", "--all")
        self.assertEqual(d["registered"], ["codex-auto-review"])
        self.assertEqual(raw_row(self.dbfile, "gpt-6.1-terra"), terra)
        for n in names:
            self.assertEqual(raw_row(self.dbfile, n), before[n], n)
        self.assertEqual((len(self.events("model_add")),
                          len(self.events("model_update"))),
                         (adds + 1, updates))
        out = self.discover("--register")
        self.assertEqual(out.splitlines()[-1], "nothing new to register")

    def test_a_name_taken_meanwhile_is_left_alone(self):
        from pmtool import models
        real = models.add_model

        def racing(conn, name, *a, **k):
            if name == "gpt-6.2-sol":
                real(conn, name, "anthropic", "theirs")
            return real(conn, name, *a, **k)

        with mock.patch.object(models, "add_model", racing):
            d = self.pj("model", "discover", "codex", "--register")
        self.assertEqual(d["registered"], ["gpt-6.2-astra", "gpt-6.1-terra"])
        self.assertEqual(d["models"][0]["state"], "taken")
        self.assertEqual(self.pj("model", "show", "gpt-6.2-sol")["model_id"],
                         "theirs")


class WhoMayRegisterTest(DiscoverCase):
    WORKER = {"PM_AGENT": "1", "PM_WORKER_TASK": "t1", "PM_HOSTS": "1"}

    def test_register_is_refused_to_a_worker_listing_is_not(self):
        with mock.patch.dict(os.environ, self.WORKER):
            out, err = self.pfail("model", "discover", "codex", "--register")
            self.assertIn("`pm model discover codex --register` is for the "
                          "PM, and this is a pm worker run", err)
            self.discover()
        self.assertNotIn("gpt-6.2-sol", [m["name"] for m in self.pj(
            "model", "list")["models"]])
        pm = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "pm-1",
              "PM_HOSTS": "1"}
        with mock.patch.dict(os.environ, pm):
            self.pm("pm", "claim")
        for who in ({"PM_AGENT": "1", "PM_HOSTS": "1"},   # a squad lead
                    dict(pm, CLAUDE_CODE_SESSION_ID="sub-1",
                         PM_PARENT_SESSION="claude-code:pm-1"),  # sub-agent
                    dict(pm, CLAUDE_CODE_SESSION_ID="other-2")):  # not PM
            with self.subTest(who=who), mock.patch.dict(os.environ, who):
                rc, out, err = self.run_pm(*self.P, "model", "discover",
                                           "codex", "--register")
                self.assertEqual(rc, 2, out + err)
                self.assertIn("is for the PM", err)
        # The user at a terminal (no agent marker) may.
        self.assertEqual(self.pj("model", "discover", "codex", "--register")
                         ["registered"][:1], ["gpt-6.2-sol"])


class VerifiedTest(DiscoverCase):
    def setUp(self):
        super().setUp()
        self.pm("model", "discover", "codex", "--register")
        self.pm("task", "add", "t2", "Task two")

    def run_on(self, slug, task, rc):
        os.environ["FAKE_EXEC_RC"] = str(rc)
        d = self.pj("worker", "launch", task, "--brief", self.brief,
                    "--model", slug)
        self.pids.append(d["pid"])
        self.wait_for(lambda: [r for r in self.pj("worker", "ps")["workers"]
                               if r["slug"] == task and
                               r["status"] != "running"])

    def test_the_first_exit_0_verifies_a_failed_run_does_not(self):
        self.run_on("gpt-6.2-astra", "t2", 1)
        d = self.pj("model", "show", "gpt-6.2-astra")["options"]["discovered"]
        self.assertIs(d["verified"], False)
        self.assertNotIn("verified_at", d)
        self.run_on("gpt-6.2-sol", "t1", 0)
        d = self.pj("model", "show", "gpt-6.2-sol")["options"]["discovered"]
        self.assertIs(d["verified"], True)
        self.assertRegex(d["verified_at"], r"^\d{4}-\d\d-\d\dT")
        show = self.pm("model", "show", "gpt-6.2-sol")
        self.assertIn("  verified: a run succeeded (%s)\n" % d["verified_at"],
                      show)
        self.assertNotIn("unverified", show)
        out = self.discover()
        self.assertIn("registered as gpt-6.2-sol (verified: a run "
                      "succeeded)", " ".join(out.split()))
        # Once: a later refresh writes nothing more.
        n = len(self.events("model_update"))
        self.pj("worker", "ps")
        self.assertEqual(len(self.events("model_update")), n)

    def test_a_model_not_discovered_is_not_touched(self):
        self.pm("model", "add", "by-hand", "--preset", "codex",
                "--model-id", "x-1")
        before = raw_row(self.dbfile, "by-hand")
        self.run_on("by-hand", "t1", 0)
        self.assertEqual(raw_row(self.dbfile, "by-hand"), before)
        self.assertFalse(codex_models.mark_verified(db.connect(), "nope"))


class ModelTestCatalogTest(DiscoverCase):
    def test_in_and_not_in_codexs_catalog(self):
        self.pm("model", "discover", "codex", "--register")
        self.pm("model", "add", "trial-cli", "--preset", "codex",
                "--model-id", "gpt-5-codex")
        self.assertIn("  catalog: model id gpt-6.2-sol in Codex's catalog",
                      self.pm("model", "test", "gpt-6.2-sol"))
        self.assertIn("  catalog: model id gpt-5-codex not in Codex's "
                      "catalog", self.pm("model", "test", "trial-cli"))
        self.assertIs(self.pj("model", "test", "trial-cli")["in_catalog"],
                      False)
        os.environ["FAKE_DEBUG"] = "none"
        self.assertIn("  catalog: Codex did not give a model list",
                      self.pm("model", "test", "trial-cli"))


class TrialDiscoversTest(TrialCase):
    def test_dry_run_uses_the_catalog_slug_for_the_native_route(self):
        out = self.script("--dry-run", "--host", "codex").stdout
        self.assertIn("worker CLI model: trial-cli (runner codex, model id "
                      "none) (Codex uses its default)", out)
        self.assertIn("task 3 to start as a sub-agent on catalog model "
                      "`gpt-6.2-sol`", out)
        self.assertNotIn("gpt-5-codex", out)
        self.assert_no_host_started()

    def test_no_list_keeps_the_codex_worker_default(self):
        _stub(os.path.join(self.stubs, "codex"), self.calls + ".codex")
        out = self.script("--dry-run", "--host", "codex").stdout
        self.assertIn("worker CLI model: trial-cli (runner codex, model id "
                      "none) (Codex uses its default)", out)
        self.assertIn("File task 3 with `--model trial-cli`.", out)
        self.assertIn("worker launch` on the codex runner.", out)
        # Only `debug models` was asked (twice: refreshed, then bundled).
        with open(self.calls + ".codex") as f:
            self.assertEqual(f.read().splitlines(), [
                "codex debug models", "codex debug models --bundled"])
        self.assert_no_host_started()


class BoardTextTest(unittest.TestCase):
    def test_settings_says_unverified(self):
        from tests.board_files import served
        js = served("settings-models.js")
        self.assertIn('"unverified: from Codex\'s catalog, no run yet"', js)
        self.assertIn('"verified: a run succeeded"', js)
        self.assertIn('["Verified", seen', js)


if __name__ == "__main__":
    unittest.main()
