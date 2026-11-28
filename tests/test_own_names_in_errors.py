"""Names pm made stay readable in more ``pm: error:`` lines
(pmtool.usage_mask.own), while what the caller typed is judged as before:

- a squad launch that lost the race to another pm process names the lead
  session that process recorded (squad_runtime._claim);
- ``pm home migrate`` refused over a held merge lock names the lock file
  it found in the old home (``merge-qa-s15-main.lock``,
  ``merge-demo-pm%2Ffix-login.lock``: they look generated to the masker).
"""

import fcntl
import io
import os
import uuid
from contextlib import redirect_stderr
from unittest import mock

from pmtool import cli, db, squad_runtime, squads, usage_mask
from tests.test_cli import CLITestCase
from tests.test_home_guards import GuardCase

MASK = usage_mask.MASK


def _fail_text(msg, usage=None):
    err = io.StringIO()
    with redirect_stderr(err):
        cli._fail(msg, False, usage=usage)
    return err.getvalue()


class SquadLaunchRace(CLITestCase):
    def setUp(self):
        super().setUp()
        usage_mask.take_own()
        self.addCleanup(usage_mask.take_own)
        self.ok("-p", "demo", "project", "set", "--goal", "g")
        self.ok("-p", "demo", "squad", "add", "api")
        self.session = str(uuid.uuid4())
        self.assertIn(MASK, usage_mask.elide("session %s" % self.session))

    def test_session_of_the_other_launch_is_readable(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        stale = squads.get_squad(conn, "demo", "api")
        # Another pm launched the lead after this one read the squad.
        squads.update_squad(conn, "demo", "api", lead_pid=4242,
                            lead_session=self.session)
        ctx = mock.Mock(project="demo", conn=conn)
        with self.assertRaises(db.Conflict) as cm:
            with squad_runtime._claim(ctx, stale):
                self.fail("the claim should be refused")
        out = _fail_text(cli._err_text(cm.exception))
        self.assertIn("launched by another pm process meanwhile", out)
        self.assertIn("(pid 4242, session %s)" % self.session, out)
        self.assertNotIn(MASK, out)

    def test_the_same_id_typed_by_the_caller_is_masked(self):
        _, err = self.pm_fail("-p", "demo", "squad", "show", self.session)
        self.assertNotIn(self.session, err)
        self.assertIn(MASK, err)


class MergeLockNames(GuardCase):
    NAMES = ("merge-qa-s15-main.lock", "merge-demo-pm%2Ffix-login.lock")

    def test_held_lock_files_are_named_in_full(self):
        for n in self.NAMES:
            self.assertIn(MASK, usage_mask.elide("lock (%s)" % n))
            f = open(os.path.join(self.old, n), "a+")
            self.addCleanup(f.close)
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        p = self.pm("home", "migrate", rc=2)
        self.assertIn("not migrating", p.stderr)
        for n in self.NAMES:
            self.assertIn("holds the merge lock (%s)" % n, p.stderr)
        self.assertNotIn(MASK, p.stderr)
        self.assertFalse(os.path.exists(self.new))

    def test_a_lock_name_the_caller_types_is_still_masked(self):
        p = self.pm("home", "migrate", "--bogus", self.NAMES[0], rc=2)
        self.assertNotIn(self.NAMES[0], p.stderr)
        self.assertIn(MASK, p.stderr)
