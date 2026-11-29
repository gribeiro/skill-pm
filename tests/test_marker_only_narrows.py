"""A run's marker only ever narrows what a process may do (fix-s18-board-docs,
qa-bug-pm-roadmap-env-widens-rights): ``PM_ROADMAP`` makes the product
owner run, and ``PM_INSIGHTS`` the Insights analyst run, only of a process
pm started for that run or of the user's own terminal. The PM, a worker,
the request assistant, a host's sub-agent or the other run that sets one
reads only (docs/roadmap.md sections 1 and 5; docs/insights-store.md
section 5)."""

import unittest

from pmtool import hosts, insights_store as st, roadmap as rm
from tests import test_roadmap as tr

PM = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "cc-pm-0001"}
OTHERS = {
    "pm": PM,
    "worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t1"},
    "assistant": {"PM_AGENT": "1", "PM_REQUEST": "demo:1"},
    "subagent": dict(PM, CLAUDE_CODE_SESSION_ID="cc-sub-0003",
                     PM_PARENT_SESSION="claude-code:cc-pm-0001"),
}


class RoadmapMarker(tr.Base):
    def test_others_with_the_marker_are_refused_say_and_add(self):
        for who, env in OTHERS.items():
            for hosts_on in (False, True):
                marked = dict(env, **{hosts.ROADMAP_ENV: "demo"})
                for argv in (("roadmap", "say", "hi"),
                             ("roadmap", "item", "add", "X", "--goal", "g")):
                    with self.subTest(who=who, hosts_on=hosts_on, argv=argv):
                        self.refuse(env, *argv, hosts_on=hosts_on)
                        self.refuse(marked, *argv, hosts_on=hosts_on)
        self.assertEqual(self.j("user", "roadmap", "show")["items"], [])
        self.assertEqual([m for m in self.j("user", "roadmap", "show")["messages"]], [])

    def test_the_callers_with_the_marker(self):
        for who, env in OTHERS.items():
            with self.subTest(who=who):
                c = rm.caller(self.conn, "demo", tr.clean_env(
                    dict(env, **{hosts.ROADMAP_ENV: "demo"})))
                self.assertEqual(c["as"], rm.AGENT)
                self.assertIn("PM_ROADMAP set (it only narrows)", c["who"])
        # The PM still reads and acknowledges without the marker.
        self.assertEqual(rm.caller(self.conn, "demo", tr.clean_env(PM))["as"],
                         rm.PM)
        # The run pm starts, and the user's own terminal, stay the owner;
        # a process that is also the analyst is not.
        for env in ({"PM_AGENT": "1"}, {}):
            with self.subTest(env=env):
                c = rm.caller(self.conn, "demo", tr.clean_env(
                    dict(env, **{hosts.ROADMAP_ENV: "demo"})))
                self.assertEqual(c["as"], rm.OWNER)
        c = rm.caller(self.conn, "demo", tr.clean_env(
            {"PM_AGENT": "1", hosts.ROADMAP_ENV: "demo",
             hosts.INSIGHTS_ENV: "1"}))
        self.assertEqual(c["as"], rm.AGENT)

    def test_the_owner_run_still_says_and_adds(self):
        self.ok("owner", "roadmap", "say", "hello")
        self.ok("owner", "roadmap", "item", "add", "Offline", "--goal", "g")
        got = self.j("user", "roadmap", "show")
        self.assertEqual([i["proposed_by"] for i in got["items"]], ["owner"])


class InsightsMarker(tr.Base):
    def caller(self, env):
        return st.caller(self.conn, "demo", tr.clean_env(env))

    def test_others_with_the_marker_read_only(self):
        for who, env in dict(OTHERS, owner={"PM_AGENT": "1",
                                            hosts.ROADMAP_ENV: "demo"}).items():
            with self.subTest(who=who):
                c = self.caller(dict(env, **{hosts.INSIGHTS_ENV: "1"}))
                self.assertEqual(c["as"], st.AGENT)
                self.assertIsNone(c["run"])
                with self.assertRaises(st.Refused):
                    st.check(c, "demo", "add")

    def test_the_analyst_run_and_the_user_stay_the_analyst(self):
        for env in ({"PM_AGENT": "1"}, {}):
            with self.subTest(env=env):
                c = self.caller(dict(env, **{hosts.INSIGHTS_ENV: "7"}))
                self.assertEqual((c["as"], c["run"]), (st.ANALYST, 7))
        self.assertEqual(self.caller(PM)["as"], st.PM)


if __name__ == "__main__":
    unittest.main()
