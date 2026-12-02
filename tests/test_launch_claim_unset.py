"""A launch claim (``launch.*`` pref) is never removed while its holder
is a confirmed live process: ``pm prefs unset`` refuses it for everyone
with the stuck-launch guidance, and the board's ``PUT /api/prefs``
refusal names ``pm recover`` instead of ``pm prefs unset``. A holder that
is gone or can't be checked is removed as before; when ``ps`` gives no
answer the user is told so and decides (``--force``).

Also the thread's top line for a wake a stuck claim refused
(``squad-thread-data.js`` ``deliveryTexts``, in node): the server's
``retry`` clause (``launch_claim.retry_text``), never "your next message
tries again".

Holders are helper processes of tests/test_launch_claim_stuck.py: each
ends by itself when this test process is gone or at its deadline, and
every test stops it."""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pmtool import cli, db, launch_claim, plugin_trust
from tests.test_launch_claim_stuck import Holders
from tests.test_server import ServerTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "pmtool", "static")
NODE = shutil.which("node")
K = launch_claim.key("squad", "web")


class _Case(Holders, ServerTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = self._tmp.name
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)

    def pm(self, *argv, agent=None):
        out, err = io.StringIO(), io.StringIO()
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        env.update(agent or {})
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(["-p", "alpha"] + list(argv))
        return rc, out.getvalue(), err.getvalue()

    def claim_row(self):
        row = self.conn.execute("SELECT value FROM prefs WHERE key = ?",
                                (K,)).fetchone()
        return json.loads(row[0]) if row else None


class UnsetLaunchClaimTest(_Case):
    def test_a_live_holders_claim_is_kept_for_the_user_and_agents(self):
        p = self.hold(self.dbfile, "alpha", "squad", "web")
        rc, out, err = self.pm("prefs", "unset", K)
        self.assertEqual(rc, 2, (out, err))
        self.assertRegex(err, r"%s is the launch claim of pm process %d "
                         r"\(claimed at \d\d:\d\d, \d+ seconds? ago\), which "
                         r"is still running: removing it would let a second "
                         r"launch start beside that one, so it was kept\. "
                         r"Wait for that launch to finish: the claim goes "
                         r"when it ends\. If it hangs, `pm recover` names it "
                         r"and, once it has held the claim too long, the "
                         r"command that stops it\." % (re.escape(K), p.pid))
        self.assertIsNotNone(self.claim_row())
        # --force doesn't override a confirmed live holder.
        rc, _, err = self.pm("prefs", "unset", K, "--force")
        self.assertEqual(rc, 2, err)
        # An agent is refused as before (pm's own claims).
        rc, _, err = self.pm("prefs", "unset", K, agent={
            "PM_AGENT": "1", "PM_WORKER_TASK": "t1"})
        self.assertEqual(rc, 2, err)
        self.assertIn("agents don't change it", err)
        self.assertNotIn("pm prefs unset", err)
        self.assertIsNotNone(self.claim_row())

    def test_a_stuck_holder_gets_the_stop_command(self):
        p = self.hold(self.dbfile, "alpha", "squad", "web")
        self.age(self.conn, K, 900, awake=900)
        rc, out, err = self.pm("prefs", "unset", K)
        self.assertEqual(rc, 2, (out, err))
        self.assertIn("which is still running: removing it would let a "
                      "second launch start beside that one, so it was kept. "
                      "A launch takes seconds, so that process looks stuck. "
                      "It is this process (its command line, as ps shows "
                      "it): ", err)
        self.assertIn("Stop it with `kill %d`: the claim then no longer "
                      "counts, and the next launch replaces it." % p.pid, err)
        self.assertNotIn("pm prefs unset", err)
        self.assertIsNotNone(self.claim_row())

    def test_a_gone_or_unchecked_holder_is_removed_as_before(self):
        p = self.hold(self.dbfile, "alpha", "squad", "web")
        p.kill()
        p.communicate()
        rc, out, err = self.pm("prefs", "unset", K)
        self.assertEqual((rc, out.strip()), (0, "unset %s (project)" % K),
                         err)
        self.assertIsNone(self.claim_row())
        # Another host's claim can't be checked from here: removed.
        self.hold(self.dbfile, "alpha", "squad", "web")
        self.conn.execute("UPDATE prefs SET value = json_set(value, '$.host',"
                          " 'elsewhere') WHERE key = ?", (K,))
        self.conn.commit()
        rc, out, err = self.pm("prefs", "unset", K)
        self.assertEqual(rc, 0, err)
        self.assertIsNone(self.claim_row())
        rc, out, _ = self.pm("prefs", "unset", K)
        self.assertEqual(out.strip(), "was not set: %s (project)" % K)

    def test_no_answer_from_ps_is_said_and_the_user_decides(self):
        p = self.hold(self.dbfile, "alpha", "squad", "web")
        with mock.patch("pmtool.squad_runtime.ps_started",
                        return_value=("unknown", None)):
            rc, out, err = self.pm("prefs", "unset", K)
            self.assertEqual(rc, 2, (out, err))
            self.assertRegex(err, r"ps gave no answer about pm process %d "
                             r"\(claimed at [^)]+\), which holds launch "
                             r"claim %s, so pm can't tell whether that "
                             r"launch is still running: removing the claim "
                             r"while it runs would let a second launch start "
                             r"beside it\. Run the command again to ask ps "
                             r"again, or add --force to remove it anyway\."
                             % (p.pid, re.escape(K)))
            self.assertIsNotNone(self.claim_row())
            rc, out, err = self.pm("prefs", "unset", K, "--force")
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), "unset %s (project); ps gave no answer "
                         "about pm process %d, which held it: removed "
                         "because of --force" % (K, p.pid))
        self.assertIsNone(self.claim_row())

    def test_a_claim_taken_after_ps_answered_is_kept(self):
        # ps judged the old claim gone; a new launch claimed meanwhile:
        # judged again under the lock without ps, it is kept.
        p = self.hold(self.dbfile, "alpha", "squad", "web")
        p.kill()
        p.communicate()
        real = launch_claim.unset_check

        def then_claimed(conn, project, k):
            out = real(conn, project, k)
            other = db.connect(self.dbfile)
            try:
                launch_claim.claim(other, "alpha", "squad", "web")
            finally:
                other.close()
            return out
        with mock.patch.object(launch_claim, "unset_check", then_claimed):
            rc, _, err = self.pm("prefs", "unset", K)
        self.assertEqual(rc, 2, err)
        self.assertIn("%s was claimed by another launch just now (pm process "
                      "%d), so it was kept" % (K, os.getpid()), err)
        self.assertEqual(self.claim_row()["pid"], os.getpid())


class PutLaunchPrefTest(_Case):
    def put(self):
        resp, data = self.request("PUT", "/api/prefs", {
            "scope": "project", "project": "alpha", "key": K, "value": None})
        self.assertEqual(resp.status, 403, data)
        return json.loads(data)["error"]

    def test_the_refusal_names_pm_recover(self):
        err = self.put()
        self.assertEqual(err, (launch_claim.PREF_HEAD % K) + " " +
                         launch_claim.PREF_HELP)
        self.assertIn("run `pm recover` in a terminal", err)
        self.assertNotIn("pm prefs unset", err)
        # A young claim adds nothing: it is a launch under way.
        self.hold(self.dbfile, "alpha", "squad", "web")
        self.assertEqual(self.put(), err)

    def test_a_stuck_holder_is_named_with_its_stop_command(self):
        p = self.hold(self.dbfile, "alpha", "squad", "web")
        self.age(self.conn, K, 900, awake=900)
        err = self.put()
        self.assertRegex(err, r"Right now pm process %d holds it \(claimed at "
                         r"[^)]*\); a launch takes seconds, so that process "
                         r"looks stuck: stop it with `kill %d`\.$"
                         % (p.pid, p.pid))
        self.assertNotIn("pm prefs unset", err)
        self.assertIsNotNone(self.claim_row())

    def test_other_internal_keys_are_not_called_launch_claims(self):
        resp, data = self.request("PUT", "/api/prefs", {
            "scope": "project", "project": "alpha", "key": "slots.hold",
            "value": 1})
        self.assertEqual(resp.status, 403, data)
        self.assertEqual(json.loads(data)["error"], "slots.hold is pm's own "
                         "bookkeeping, not a board preference: the board "
                         "never changes it")


THREAD_RUN = r"""
import { deliveryTexts } from "./data.mjs";
const notes = JSON.parse(process.argv[2]);
const out = {};
for (const [k, n] of Object.entries(notes)) {
  const d = {thread: {project: "p", lead: "unreachable", notices: n ? [n] : [], messages: [], reads: {}}};
  out[k] = deliveryTexts(d, "web", Date.parse("2026-12-02T10:00:00Z"));
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class StuckTopLineTest(unittest.TestCase):
    """The thread's "Can't be reached" line, in node."""

    def run_node(self, notes):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(STATIC, "squad-thread-data.js"),
                  encoding="utf-8") as f:
            js = f.read()
        js = js.replace('from "/core.js"', 'from "./core.mjs"').replace(
            'from "/request-wait.js"', 'from "./wait.mjs"')
        files = {"data.mjs": js, "run.mjs": THREAD_RUN,
                 "core.mjs": "export function api() {}\nexport function "
                             "enc(s) { return s; }\nexport function "
                             "squadRow() { return null; }\n",
                 "wait.mjs": "export function span() { return '1 min'; }\n"}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"),
                              json.dumps(notes)], cwd=tmp,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_stuck_says_what_tries_again(self):
        retry = launch_claim.retry_text({"pid": 4242, "stop": "kill 4242"},
                                        "web")
        out = self.run_node({
            "stuck": {"kind": "wake_failed", "cause": "stuck",
                      "retry": retry},
            "other": {"kind": "wake_failed", "cause": None, "retry": None}})
        self.assertEqual(out["stuck"]["head"], "Can't be reached")
        self.assertEqual(out["stuck"]["detail"],
                         "The lead could not be woken, so nobody has read "
                         "your messages yet: another start of this lead "
                         "looks stuck. Once pm process 4242 has stopped "
                         "(kill 4242), your next message or Start tries "
                         "again (or pm squad wake web).")
        self.assertNotIn("Your next message tries again",
                         out["stuck"]["detail"])
        # Any other failure: a retry may work, as before.
        self.assertIn("Your next message tries again, or run pm squad wake "
                      "web.", out["other"]["detail"])


if __name__ == "__main__":
    unittest.main()
