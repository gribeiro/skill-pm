"""Event hooks, before hooks and the hooks.json bridge (design 7.2, 12).

The core wiring (``db._log`` observer, ``cli.main`` flush, veto calls in
``cmd_merge``/``cmd_integrate``/``cmd_run_start``) is not in place yet, so
these tests emulate the observer by wrapping ``db._log`` with
``boot.note_event`` and call ``flush_events``/``before`` directly, with a
real temp DB and events logged by real ``pmtool.db`` functions.
"""

import json
import os
import shlex
import sys
import time
import types
from unittest import mock

from pmtool import cli, db
from pmtool.plugins import Veto, boot, hooks
from pmtool.plugins import kernel as kernel_mod
from pmtool.plugins import state as state_mod

from tests.test_plugin_support import PluginTestCase, REAL_BUILTIN_DIR


class FakeCtx:
    """Just what boot.before_merge/before_run_start use of cli.Context."""

    def __init__(self, conn, project, repo):
        self.conn = conn
        self.project = project
        self.repo = repo

    def repo_root(self):
        raise RuntimeError("not a git repository")


class HooksTestCase(PluginTestCase):
    def setUp(self):
        super().setUp()
        self.conn = db.connect()
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "demo")
        self.calls_file = os.path.join(self.marks, "calls")
        hooks.discard()
        self.addCleanup(hooks.discard)
        self.addCleanup(boot.reset)
        orig = db._log

        def observed(conn, project, kind, task_id=None, data=None):
            eid = orig(conn, project, kind, task_id, data)
            boot.note_event(eid, kind)
            return eid

        p = mock.patch.object(db, "_log", observed)
        p.start()
        self.addCleanup(p.stop)

    def calls(self):
        try:
            with open(self.calls_file) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def rec_code(self):
        """Python source defining ``rec(tag)`` (append a line to calls)."""
        return ("import json, time\n"
                "from pmtool.plugins import Veto\n"
                "def rec(tag):\n"
                "    with open(%r, 'a') as f: f.write(str(tag) + '\\n')\n"
                % self.calls_file)

    def load(self, *names, builtin_dir=None):
        k = self.kernel(**({"builtin_dir": builtin_dir} if builtin_dir
                           else {}))
        k.load(self.state(*names))
        return k

    def task(self, slug="t1"):
        return db.add_task(self.conn, "demo", slug, "Task %s" % slug)


class EventDispatchTest(HooksTestCase):
    def test_dispatch_after_commit_only(self):
        self.plugin("watch", self.rec_code() + """
def setup(api):
    def seen(h, e):
        row = h.conn.execute("SELECT title FROM tasks WHERE id = ?",
                             (e["task_id"],)).fetchone()
        rec("%s %s %s %s" % (h.plugin.name, e["kind"], e["data"]["slug"],
                             row["title"]))
    api.on_event("task_add", seen)
""", provides={"hooks": ["event:task_add"]})
        k = self.load("watch")
        self.task("t1")
        self.assertEqual(len(hooks.pending()), 1)
        self.assertEqual(self.calls(), [])  # nothing at log/commit time
        out = boot.flush_events("cli", kernel=k)
        self.assertEqual(out, {"events": 1, "calls": 1, "failures": 0,
                               "skipped": 0})
        self.assertEqual(self.calls(), ["watch task_add t1 Task t1"])
        self.assertEqual(hooks.pending(), [])
        # Each event is dispatched once.
        boot.flush_events("cli", kernel=k)
        self.assertEqual(len(self.calls()), 1)

    def test_rolled_back_events_are_not_dispatched(self):
        self.plugin("all", self.rec_code() + """
def setup(api):
    api.on_event("*", lambda h, e: rec(e["kind"] + " " + e["data"].get("n", "")))
""", provides={"hooks": ["event:*"]})
        k = self.load("all")
        with self.assertRaises(RuntimeError):
            with self.conn:
                db._log(self.conn, "demo", "comment", None, {"n": "lost"})
                raise RuntimeError("roll back")
        self.assertEqual(len(hooks.pending()), 1)
        # sqlite may hand the rolled-back id to the next insert; the kind
        # recorded by the observer keeps it apart.
        db.log_event(self.conn, "demo", "status", None, {"n": "kept"})
        out = boot.flush_events("cli", kernel=k)
        self.assertEqual(self.calls(), ["status kept"])
        self.assertEqual(out["events"], 1)
        # An id noted with another kind (someone else's row) is skipped.
        eid = db.log_event(self.conn, "demo", "merge", None, {"n": "other"})
        hooks.discard()
        boot.note_event(eid, "comment")
        boot.flush_events("cli", kernel=k)
        self.assertEqual(self.calls(), ["status kept"])

    def test_kind_filtering(self):
        self.plugin("picky", self.rec_code() + """
def setup(api):
    api.on_event(["merge", "sprint_*"], lambda h, e: rec(e["kind"]))
""", provides={"hooks": ["event:merge", "event:sprint_*"]})
        k = self.load("picky")
        self.task("t1")
        for kind in ("status", "merge", "sprint_start", "comment",
                     "sprint_close", "run_start"):
            db.log_event(self.conn, "demo", kind, None, {})
        out = boot.flush_events("cli", kernel=k)
        self.assertEqual(self.calls(), ["merge", "sprint_start",
                                        "sprint_close"])
        self.assertEqual(out["events"], 7)
        self.assertEqual(out["calls"], 3)

    def test_order_is_mount_then_registration(self):
        code = self.rec_code() + """
def setup(api):
    api.on_event("*", lambda h, e: rec(api.name + ":1:" + e["kind"]))
    api.on_event("*", lambda h, e: rec(api.name + ":2:" + e["kind"]))
    api.before_merge(lambda h, r: rec(api.name + ":before"))
"""
        prov = {"hooks": ["event:*", "before_merge"]}
        self.plugin("zzz", code, provides=prov)
        self.plugin("mmm", code, provides=prov)
        self.plugin("aaa", code, provides=prov, requires={"zzz": ">=1"})
        k = self.load("aaa", "mmm", "zzz")
        self.assertEqual(k.mounted, ["mmm", "zzz", "aaa"])
        db.log_event(self.conn, "demo", "comment", None, {})
        db.log_event(self.conn, "demo", "status", None, {})
        boot.flush_events("cli", kernel=k)
        expect = []
        for kind in ("comment", "status"):
            for p in ("mmm", "zzz", "aaa"):
                expect += ["%s:1:%s" % (p, kind), "%s:2:%s" % (p, kind)]
        self.assertEqual(self.calls(), expect)
        os.remove(self.calls_file)
        self.assertIsNone(boot.before("before_merge", {"project": "demo"},
                                      kernel=k))
        self.assertEqual(self.calls(), ["mmm:before", "zzz:before",
                                        "aaa:before"])

    def test_events_logged_by_hooks_are_not_redispatched(self):
        self.plugin("echo", self.rec_code() + """
from pmtool import db
def setup(api):
    def again(h, e):
        rec(e["kind"])
        db.log_event(h.conn, "demo", "comment", None, {"from": "hook"})
    api.on_event("*", again)
""", provides={"hooks": ["event:*"]})
        k = self.load("echo")
        db.log_event(self.conn, "demo", "status", None, {})
        boot.flush_events("cli", kernel=k)
        self.assertEqual(hooks.pending(), [])
        boot.flush_events("cli", kernel=k)
        self.assertEqual(self.calls(), ["status"])
        kinds = [e["kind"] for e in db.list_events(self.conn, "demo")]
        self.assertIn("comment", kinds)  # the hook's write did land

    def test_hooks_get_a_copy_of_the_event(self):
        self.plugin("mutate", self.rec_code() + """
def setup(api):
    def first(h, e):
        e["data"]["x"] = "changed"
    api.on_event("*", first)
    api.on_event("*", lambda h, e: rec(e["data"]["x"]))
""", provides={"hooks": ["event:*"]})
        k = self.load("mutate")
        db.log_event(self.conn, "demo", "comment", None, {"x": "orig"})
        boot.flush_events("cli", kernel=k)
        self.assertEqual(self.calls(), ["orig"])

    def test_flush_limits(self):
        self.plugin("slowish", self.rec_code() + """
def setup(api):
    api.on_event("*", lambda h, e: (time.sleep(0.3), rec(e["kind"])))
""", provides={"hooks": ["event:*"]})
        k = self.load("slowish")
        with mock.patch.object(hooks, "MAX_IDS", 3):
            for i in range(5):
                db.log_event(self.conn, "demo", "comment", None, {"i": i})
            self.assertEqual(len(hooks.pending()), 3)
        out = hooks.flush_events("cli", kernel=k, budget=0.5)
        self.assertEqual(out["events"], 3)
        self.assertLess(out["calls"], 3)
        self.assertGreater(out["skipped"], 0)
        log = self.read_log()
        self.assertIn("2 older event ids dropped", log)
        self.assertIn("over the 0.5s budget", log)

    def test_nothing_to_do(self):
        # No kernel, no hooks, safe mode: ids are just dropped.
        db.log_event(self.conn, "demo", "comment", None, {})
        self.assertEqual(boot.flush_events("cli")["calls"], 0)
        self.assertEqual(hooks.pending(), [])
        db.log_event(self.conn, "demo", "comment", None, {})
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            self.assertIsNone(boot.flush_events("cli"))
        self.assertEqual(hooks.pending(), [])

    def test_observer_follows_event_hooks(self):
        with mock.patch.object(db, "_on_log", None, create=True):
            self.plugin("quiet", "def setup(api): pass")
            k = self.load("quiet")
            self.assertFalse(hooks.install_observer(k))
            self.assertIsNone(db._on_log)
            self.plugin("loud", "def setup(api): api.on_event('x', print)",
                        provides={"hooks": ["event:x"]})
            k2 = self.load("loud")
            self.assertTrue(hooks.install_observer(k2))
            self.assertIs(db._on_log, boot.note_event)
            boot.reset()
            self.assertIsNone(db._on_log)


class IsolationTest(HooksTestCase):
    def test_raising_hook_does_not_stop_others_or_pm(self):
        self.plugin("broken", self.rec_code() + """
def setup(api):
    def boom(h, e):
        raise RuntimeError("boom")
    api.on_event("*", boom)
    api.on_event("*", lambda h, e: rec("broken:after"))
    api.on_event("*", lambda h, e: (_ for _ in ()).throw(SystemExit(3)))
""", provides={"hooks": ["event:*"]})
        self.plugin("fine", self.rec_code() + """
def setup(api):
    api.on_event("*", lambda h, e: rec("fine"))
""", provides={"hooks": ["event:*"]})
        k = self.load("broken", "fine")
        db.log_event(self.conn, "demo", "comment", None, {})
        with mock.patch.object(hooks, "PLUGIN_ERROR_EVENTS", False):
            out = boot.flush_events("cli", kernel=k)
        self.assertEqual(out["failures"], 2)
        self.assertEqual(self.calls(), ["broken:after", "fine"])
        log = self.read_log()
        self.assertIn("plugin broken failed in event comment: RuntimeError: "
                      "boom", log)
        self.assertIn("Traceback", log)
        self.assertIn("SystemExit", log)
        # Recorded where `pm plugin doctor` reads it.
        self.assertIn("event comment", k.plugins["broken"].error)
        status = state_mod.read_status(home=self.home)
        self.assertIn("event comment", status["broken"]["error"])
        self.assertIsNone(status["fine"]["error"])
        # No plugin_error events while the switch is off.
        kinds = [e["kind"] for e in db.list_events(self.conn, "demo")]
        self.assertNotIn("plugin_error", kinds)

    def test_plugin_error_events_on_by_default(self):
        self.assertTrue(hooks.PLUGIN_ERROR_EVENTS)

    def test_plugin_error_events_behind_switch(self):
        self.plugin("broken", """
def setup(api):
    def boom(h, e):
        raise RuntimeError("boom")
    api.on_event("comment", boom)
""", provides={"hooks": ["event:comment"]})
        k = self.load("broken")
        eid = db.log_event(self.conn, "demo", "comment", None, {})
        with mock.patch.object(hooks, "PLUGIN_ERROR_EVENTS", True):
            boot.flush_events("cli", kernel=k)
        ev = db.list_events(self.conn, "demo", limit=1)[0]
        self.assertEqual(ev["kind"], "plugin_error")
        self.assertEqual(ev["data"]["plugin"], "broken")
        self.assertEqual(ev["data"]["point"], "event comment")
        self.assertEqual(ev["data"]["event_id"], eid)
        self.assertIn("RuntimeError: boom", ev["data"]["error"])
        # Logged during the flush: not noted, so never re-dispatched.
        self.assertEqual(hooks.pending(), [])

    def test_event_hook_timeout(self):
        self.plugin("hangs", self.rec_code() + """
def setup(api):
    api.on_event("*", lambda h, e: (time.sleep(3), rec("late")), timeout=0.2)
""", provides={"hooks": ["event:*"]})
        self.plugin("next", self.rec_code() + """
def setup(api):
    api.on_event("*", lambda h, e: rec("next"))
""", provides={"hooks": ["event:*"]})
        k = self.load("hangs", "next")
        db.log_event(self.conn, "demo", "comment", None, {})
        t0 = time.monotonic()
        out = boot.flush_events("cli", kernel=k)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(out["failures"], 1)
        self.assertEqual(self.calls(), ["next"])
        self.assertIn("plugin hangs failed in event comment: TimeoutError: "
                      "timed out after 0.2s", self.read_log())

    def wait_calls(self, n, seconds=10):
        deadline = time.monotonic() + seconds
        while len(self.calls()) < n and time.monotonic() < deadline:
            time.sleep(0.02)
        return self.calls()

    def test_a_timed_out_hook_cannot_reach_the_next_store(self):
        """A timed-out hook thread keeps running. It must not open the
        store PM_DB names later (the next test's) nor write through a
        connection it opened before the timeout."""
        self.plugin("late", self.rec_code() + """
def try_(tag, fn):
    try:
        fn()
        rec(tag + " ok")
    except Exception as e:
        rec("%s %s: %s" % (tag, type(e).__name__, e))

def opened_late(h, e):
    time.sleep(0.6)
    try_("open", lambda: h.conn)

def opened_early(h, e):
    conn = h.conn
    time.sleep(0.6)
    def write():
        conn.execute("INSERT INTO prefs (scope, key, value, updated) "
                     "VALUES ('global', 'late.write', '1', 'x')")
        conn.commit()
    try_("write", write)

def setup(api):
    api.on_event("comment", opened_late, timeout=0.2)
    api.on_event("comment", opened_early, timeout=0.2)
""", provides={"hooks": ["event:comment"]})
        k = self.load("late")
        db.log_event(self.conn, "demo", "comment", None, {})
        out = boot.flush_events("cli", kernel=k)
        self.assertEqual(out["failures"], 2)
        # The next test: another store.
        nxt = os.path.join(self.tmp, "next", "pm.db")
        with mock.patch.dict(os.environ, {"PM_DB": nxt}):
            got = sorted(self.wait_calls(2))
        self.assertEqual(len(got), 2, got)
        self.assertTrue(got[0].startswith("open HookCancelled:"), got)
        self.assertTrue(got[1].startswith("write DatabaseError: not "
                                          "authorized"), got)
        self.assertFalse(os.path.exists(nxt))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM prefs WHERE key = 'late.write'").fetchone())

    def test_a_hook_in_time_uses_the_store_of_its_call(self):
        self.plugin("ontime", self.rec_code() + """
def hook(h, e):
    h.conn.execute("INSERT INTO prefs (scope, key, value, updated) "
                   "VALUES ('global', 'ontime', '1', 'x')")
    h.conn.commit()
    rec("done")

def setup(api):
    api.on_event("comment", hook, timeout=5)
""", provides={"hooks": ["event:comment"]})
        k = self.load("ontime")
        db.log_event(self.conn, "demo", "comment", None, {})
        self.assertEqual(boot.flush_events("cli", kernel=k)["failures"], 0)
        self.assertEqual(self.calls(), ["done"])
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM prefs WHERE key = 'ontime'").fetchone())

    def test_boot_wrappers_never_raise(self):
        with mock.patch.object(hooks, "flush_events",
                               side_effect=RuntimeError("bug")):
            self.assertIsNone(boot.flush_events("cli"))
        with mock.patch.object(hooks, "before",
                               side_effect=RuntimeError("bug")):
            self.assertIsNone(boot.before("before_merge", {}))
        with mock.patch.object(hooks, "note_event",
                               side_effect=RuntimeError("bug")):
            boot.note_event(1)
        self.assertIn("boot.flush_events failed: RuntimeError: bug",
                      self.read_log())
        self.assertIn("boot.before before_merge failed", self.read_log())


class BeforeHookTest(HooksTestCase):
    def setUp(self):
        super().setUp()
        self.ctx = FakeCtx(self.conn, "demo", self.repo)

    def gate_plugins(self):
        self.plugin("aaa", self.rec_code() + """
def setup(api):
    api.before_merge(lambda h, r: rec("aaa " + json.dumps(r, sort_keys=True)))
    api.before_run_start(lambda h, r: rec("aaa run " + r["model"]))
""", provides={"hooks": ["before_merge", "before_run_start"]})
        self.plugin("bbb", self.rec_code() + """
def setup(api):
    api.before_merge(lambda h, r: Veto("%s is frozen" % r["project"]))
    def run(h, r):
        raise Veto("no budget left")
    api.before_run_start(run)
""", provides={"hooks": ["before_merge", "before_run_start"]})
        self.plugin("ccc", self.rec_code() + """
def setup(api):
    api.before_merge(lambda h, r: rec("ccc"))
    api.before_run_start(lambda h, r: rec("ccc"))
""", provides={"hooks": ["before_merge", "before_run_start"]})
        return self.load("aaa", "bbb", "ccc")

    def test_veto_with_reason(self):
        k = self.gate_plugins()
        v = boot.before("before_merge", {"project": "demo"}, kernel=k)
        self.assertIsInstance(v, Veto)
        self.assertEqual((v.plugin, v.reason), ("bbb", "demo is frozen"))
        self.assertEqual(len(self.calls()), 1)  # ccc never asked
        self.assertIn("plugin bbb refused before_merge: demo is frozen",
                      self.read_log())

    def test_before_merge_raises_pm_error(self):
        k = self.gate_plugins()
        t = self.task("fix-login")
        args = types.SimpleNamespace(into=None, force=True, no_tests=False)
        with self.assertRaises(cli.PMError) as cm:
            boot.before_merge(self.ctx, t, args, target="main", kernel=k)
        self.assertEqual(str(cm.exception),
                         "merge refused by plugin bbb: demo is frozen")
        req = json.loads(self.calls()[0][len("aaa "):])
        self.assertEqual(req["kind"], "merge")
        self.assertEqual(req["slug"], "fix-login")
        self.assertEqual(req["branch"], "pm/fix-login")
        self.assertEqual(req["target"], "main")
        self.assertEqual(req["task"]["id"], t["id"])
        self.assertTrue(req["force"])
        self.assertIsNone(req["squad"])
        # The JSON error the CLI prints for it.
        out = mock.Mock()
        with mock.patch.object(cli, "_emit_json", out), \
                mock.patch("sys.stderr"):
            self.assertEqual(cli._fail(str(cm.exception), True), 2)
        out.assert_called_once_with(
            {"error": "merge refused by plugin bbb: demo is frozen"})

    def test_integrate_request(self):
        k = self.gate_plugins()
        args = types.SimpleNamespace(force=False)
        with self.assertRaises(cli.PMError) as cm:
            boot.before_merge(self.ctx, None, args, kind="integrate",
                              branch="squad/api", target="main", squad="api",
                              kernel=k)
        self.assertTrue(str(cm.exception).startswith(
            "integrate refused by plugin bbb"))
        req = json.loads(self.calls()[0][len("aaa "):])
        self.assertEqual((req["kind"], req["slug"], req["branch"],
                          req["squad"]), ("integrate", None, "squad/api",
                                          "api"))

    def test_raised_veto_on_run_start(self):
        k = self.gate_plugins()
        t = self.task("t1")
        args = types.SimpleNamespace(model="opus", note=None, force=False)
        with self.assertRaises(cli.PMError) as cm:
            boot.before_run_start(self.ctx, t, args, kernel=k)
        self.assertEqual(str(cm.exception),
                         "run start refused by plugin bbb: no budget left")
        self.assertEqual(self.calls(), ["aaa run opus"])
        # A raised Veto is a refusal, not a failure.
        self.assertIsNone(k.plugins["bbb"].error)
        self.assertNotIn("plugin bbb failed", self.read_log())

    def test_allowed_and_no_hooks(self):
        self.plugin("yes", "def setup(api): api.before_merge(lambda h, r: None)",
                    provides={"hooks": ["before_merge"]})
        k = self.load("yes")
        args = types.SimpleNamespace(into=None)
        self.assertIsNone(boot.before_merge(self.ctx, self.task(), args,
                                            kernel=k))
        self.assertIsNone(boot.before_run_start(self.ctx, self.task("t2"),
                                                args, kernel=k))
        self.assertIsNone(boot.before("before_merge", {}))  # no kernel
        with mock.patch.dict(os.environ, {"PM_NO_PLUGINS": "1"}):
            self.assertIsNone(boot.before("before_merge", {}, kernel=k))

    def test_failing_hooks_fail_open_unless_deny(self):
        self.plugin("crashy", self.rec_code() + """
def setup(api):
    def boom(h, r):
        raise RuntimeError("boom")
    api.before_merge(boom)
    api.before_merge(lambda h, r: time.sleep(3), timeout=0.2)
    api.before_merge(lambda h, r: rec("still asked"))
""", provides={"hooks": ["before_merge"]})
        k = self.load("crashy")
        t0 = time.monotonic()
        self.assertIsNone(boot.before("before_merge", {"project": "demo"},
                                      kernel=k))
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(self.calls(), ["still asked"])
        log = self.read_log()
        self.assertIn("plugin crashy failed in before_merge: RuntimeError: "
                      "boom", log)
        self.assertIn("TimeoutError: timed out after 0.2s", log)

    def test_deny_on_error(self):
        self.plugin("strict", """
import time
def setup(api):
    api.before_merge(lambda h, r: time.sleep(3), timeout=0.2,
                     on_error="deny")
""", provides={"hooks": ["before_merge"]})
        k = self.load("strict")
        v = boot.before("before_merge", {"project": "demo"}, kernel=k)
        self.assertEqual(v.plugin, "strict")
        self.assertEqual(v.reason, "plugin strict failed: TimeoutError: "
                                   "timed out after 0.2s")


# ------------------------------------------------------------------ bridge

POST_SCRIPT = """
import json, os, sys
payload = json.load(sys.stdin)
payload["env"] = {k: os.environ.get(k) for k in
                  ("PM_PROJECT", "PM_EVENT_KIND", "PM_PLUGIN_ROOT",
                   "CLAUDE_PROJECT_DIR")}
payload["real_cwd"] = os.getcwd()
with open(sys.argv[1], "a") as f:
    f.write(json.dumps(payload) + "\\n")
"""

GATE_SCRIPT = """
import json, sys
req = json.load(sys.stdin)["request"]
with open(sys.argv[1], "a") as f:
    f.write(json.dumps(req) + "\\n")
sys.stderr.write("release %s is frozen\\n" % req["project"])
sys.exit(2)
"""

BLOCK_JSON_SCRIPT = """
import json, sys
json.load(sys.stdin)
print(json.dumps({"decision": "block", "reason": "over budget"}))
"""

FAIL_SCRIPT = "import sys; sys.stderr.write('oops'); sys.exit(1)\n"
SLEEP_SCRIPT = "import time; time.sleep(10)\n"


class BridgeTest(HooksTestCase):
    def setUp(self):
        super().setUp()
        self.hdir = os.path.join(self.tmp, "hookfiles")
        self.work = os.path.join(self.tmp, "work")
        os.makedirs(self.hdir)
        os.makedirs(self.work)
        self.out = os.path.join(self.marks, "bridge.jsonl")
        self.ctx = FakeCtx(self.conn, "demo", self.work)

    def script(self, name, text):
        path = os.path.join(self.hdir, name)
        with open(path, "w") as f:
            f.write(text)
        return "%s %s %s" % (shlex.quote(sys.executable), shlex.quote(path),
                             shlex.quote(self.out))

    def hooks_file(self, config, name="hooks.json"):
        path = os.path.join(self.hdir, name)
        with open(path, "w") as f:
            json.dump(config, f)
        return path

    def bridge_kernel(self):
        root = os.path.join(REAL_BUILTIN_DIR, "hooks-bridge")
        k = self.kernel(builtin_dir=REAL_BUILTIN_DIR)
        st = state_mod.State({"hooks-bridge": self.record(root, "builtin")})
        # The default-enabled built-ins (burnup, gitlinks) mount too.
        self.assertIn("hooks-bridge", k.load(st))
        self.bridge = k.registrations("event")[0].func.__self__
        return k

    def outputs(self):
        try:
            with open(self.out) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []

    def test_not_enabled_by_default(self):
        k = self.kernel(builtin_dir=REAL_BUILTIN_DIR)
        self.assertNotIn("hooks-bridge", k.load(state_mod.State()))
        self.assertEqual(k.plugins["hooks-bridge"].state, "available")

    def test_post_event_command_gets_json_stdin(self):
        k = self.bridge_kernel()
        path = self.hooks_file({"hooks": {
            "PostEvent": [{"matcher": "task_add|merge",
                           "hooks": [{"type": "command",
                                      "command": self.script("post.py",
                                                             POST_SCRIPT)},
                                     {"type": "prompt", "prompt": "x"}]}],
            "PreToolUse": [{"hooks": []}]}})
        self.bridge.add_file(self.conn, path)
        hooks.discard()  # the pref_set of add_file
        t = self.task("t1")
        db.log_event(self.conn, "demo", "status", t["id"], {})
        out = boot.flush_events("cli", repo=self.work, kernel=k)
        self.assertEqual(out["failures"], 0)
        got = self.outputs()
        self.assertEqual(len(got), 1)
        p = got[0]
        self.assertEqual(p["hook_event_name"], "PostEvent")
        self.assertEqual(p["project"], "demo")
        self.assertEqual(p["event"]["kind"], "task_add")
        self.assertEqual(p["event"]["data"]["slug"], "t1")
        self.assertEqual(p["cwd"], self.work)
        self.assertEqual(os.path.realpath(p["real_cwd"]),
                         os.path.realpath(self.work))
        self.assertEqual(p["env"], {"PM_PROJECT": "demo",
                                    "PM_EVENT_KIND": "task_add",
                                    "PM_PLUGIN_ROOT": self.hdir,
                                    "CLAUDE_PROJECT_DIR": self.work})
        log = self.read_log()
        self.assertIn("'PreToolUse' is not used by pm", log)
        self.assertIn("only type \"command\" hooks", log)

    def test_pre_merge_command_vetoes(self):
        k = self.bridge_kernel()
        self.bridge.add_file(self.conn, self.hooks_file({"hooks": {
            "PreMerge": [
                {"matcher": "integrate",
                 "hooks": [{"type": "command",
                            "command": self.script("fail.py", FAIL_SCRIPT)}]},
                {"hooks": [{"type": "command",
                            "command": self.script("gate.py", GATE_SCRIPT)}]}],
        }}))
        t = self.task("fix-login")
        args = types.SimpleNamespace(into=None, force=False, no_tests=False)
        with self.assertRaises(cli.PMError) as cm:
            boot.before_merge(self.ctx, t, args, target="main", kernel=k)
        self.assertEqual(str(cm.exception), "merge refused by plugin "
                         "hooks-bridge: release demo is frozen")
        req = self.outputs()[0]
        self.assertEqual((req["kind"], req["slug"], req["target"]),
                         ("merge", "fix-login", "main"))
        # The integrate-only failing command did not run for a merge.
        self.assertNotIn("oops", self.read_log())

    def test_pre_hooks_json_block_and_non_blocking_errors(self):
        k = self.bridge_kernel()
        self.bridge.add_file(self.conn, self.hooks_file({"hooks": {
            "PreRunStart": [{"matcher": "run_start", "hooks": [
                {"type": "command",
                 "command": self.script("fail.py", FAIL_SCRIPT)},
                {"type": "command",
                 "command": self.script("block.py", BLOCK_JSON_SCRIPT)}]}],
            "PostEvent": [{"hooks": [
                {"type": "command",
                 "command": self.script("gate.py", GATE_SCRIPT)}]}]}}))
        args = types.SimpleNamespace(model=None, note=None, force=False)
        with self.assertRaises(cli.PMError) as cm:
            boot.before_run_start(self.ctx, self.task(), args, kernel=k)
        self.assertEqual(str(cm.exception), "run start refused by plugin "
                         "hooks-bridge: over budget")
        log = self.read_log()
        self.assertIn("command", log)
        self.assertIn("failed: exited 1: oops", log)

    def test_timeout(self):
        k = self.bridge_kernel()
        path = self.hooks_file({"hooks": {"PreMerge": [{"hooks": [
            {"type": "command", "timeout": 0.5,
             "command": self.script("sleep.py", SLEEP_SCRIPT)}]}]}})
        self.bridge.add_file(self.conn, path)
        req = {"kind": "merge", "project": "demo"}
        t0 = time.monotonic()
        self.assertIsNone(boot.before("before_merge", req, repo=self.work,
                                      kernel=k))
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertIn("timed out after 0.5s and was killed", self.read_log())
        # With on_error "deny" a timeout refuses.
        path = self.hooks_file({"hooks": {"PreMerge": [{"hooks": [
            {"type": "command", "timeout": 0.5, "on_error": "deny",
             "command": self.script("sleep.py", SLEEP_SCRIPT)}]}]}})
        self.bridge.add_file(self.conn, path)
        v = boot.before("before_merge", req, repo=self.work, kernel=k)
        self.assertEqual(v.plugin, "hooks-bridge")
        self.assertIn("failed: timed out after 0.5s", v.reason)

    def test_only_pinned_unchanged_files_run(self):
        k = self.bridge_kernel()
        gate = {"hooks": {"PreMerge": [{"hooks": [
            {"type": "command",
             "command": self.script("gate.py", GATE_SCRIPT)}]}]}}
        path = self.hooks_file(gate)
        req = {"kind": "merge", "project": "demo"}
        # Listed without a digest (written to the reserved, trust-gated
        # pref directly): skipped.
        prefs_value = [path]
        from pmtool import prefs
        prefs.set_pref(self.conn, "global", "plugins.hooks-bridge.files",
                       prefs_value)
        self.assertIsNone(boot.before("before_merge", req, kernel=k))
        self.assertIn("skipped: unpinned", self.read_log())
        self.bridge.add_file(self.conn, path)
        self.assertIsNotNone(boot.before("before_merge", req, kernel=k))
        with open(path, "a") as f:
            f.write("\n")
        self.assertIsNone(boot.before("before_merge", req, kernel=k))
        self.assertIn("skipped: changed", self.read_log())
        self.assertEqual(
            [f["state"] for f in self.bridge.listing(self.conn)], ["changed"])
        self.assertEqual(len(self.outputs()), 1)

    def test_hooks_command(self):
        self.bridge_kernel()
        path = self.hooks_file({"hooks": {}})
        ctx = FakeCtx(self.conn, "demo", self.work)
        add = types.SimpleNamespace(action="add", path=path)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            with self.assertRaises(ValueError):
                self.bridge.cmd_hooks(ctx, add)
        mod = sys.modules[kernel_mod.module_name("hooks-bridge")]
        with mock.patch.object(mod, "TRUST_CHECK", False):
            data, text = self.bridge.cmd_hooks(ctx, add)
        self.assertEqual(data["path"], os.path.realpath(path))
        data, text = self.bridge.cmd_hooks(
            ctx, types.SimpleNamespace(action="list", path=None))
        self.assertEqual(data["files"][0]["state"], "ok")
        self.bridge.cmd_hooks(ctx, types.SimpleNamespace(action="remove",
                                                         path=path))
        self.assertEqual(self.bridge.files(self.conn), [])
        with self.assertRaises(ValueError):
            self.bridge.add_file(self.conn, os.path.join(self.hdir, "nope"))
