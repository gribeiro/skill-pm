"""What only the user decides about squad types (pmtool/squad_grants.py,
pmtool/squad_grants_cli.py): accepting a type that isn't built in, one
version of its file at a time, and granting a squad the tools its type
asks for (``needs: web``).

Covered: a grant and what it adds to the lead's command line (compared
byte for byte with the same launch adding nothing), the launch and resume
refused before any claim when a needed tool wasn't granted, a grant for a
tool the type doesn't need adding nothing, a ``build`` squad unchanged;
acceptance, a changed file refused until accepted again, withdrawal;
every path an agent could use to accept or grant (the commands as an
agent, ``pm prefs``, the board's prefs write with the page's token) and
the events the user sees afterwards.

The user at a terminal is ``PM_PLUGIN_TRUST=1`` on the temp database, as
in tests/test_plugin_cli.py. No real claude ever starts: launches are dry
runs."""

import json
import os
from unittest import mock

from pmtool import db, squad_grants, squads
from tests.test_server import ServerTestCase
from tests.test_squad_reach import Base as WakeBase
from tests.test_squad_type_on_squads import TypeCase, plain

USER = {"PM_PLUGIN_TRUST": "1"}
AGENTS = ({"CLAUDECODE": "1"}, {"PM_AGENT": "1"}, {"CODEX_THREAD_ID": "t"},
          {"ANTIGRAVITY_AGENT": "1"})
WEB = ["WebFetch", "WebSearch"]


def opt(argv, flag):
    return argv[argv.index(flag) + 1]


def allowed(argv):
    return argv[argv.index("--allowedTools") + 1:]


class GrantCase(TypeCase):
    def as_user(self, *argv):
        with mock.patch.dict(os.environ, USER):
            return self.pm(*argv)

    def as_user_j(self, *argv):
        with mock.patch.dict(os.environ, USER):
            return self.pj(*argv)

    def events(self, kind):
        conn = db.connect()
        try:
            return [e for e in db.list_events(conn, "demo", limit=500)
                    if e["kind"] == kind]
        finally:
            conn.close()

    def user_type(self, name="grant", source="writing", extra=""):
        """A type file of the user's: a copy of ``source`` (plus
        ``extra`` in its Lead section)."""
        self.pm("squad", "type", "new", name, "--from", source)
        path = os.path.join(self.home, "templates", "squads", name + ".md")
        if extra:
            self.edit(path, extra)
        return path

    def edit(self, path, extra):
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("## Worker\n", extra + "\n\n## Worker\n"))


class SquadGrantTest(GrantCase):
    REFUSAL = ("squad api wasn't launched: type research of squad api asks "
               "for web access (WebFetch, WebSearch), which you haven't "
               "granted to this squad: run `pm squad grant api web` "
               "yourself in a terminal to grant it, or give the squad "
               "another type")

    def test_refused_without_the_grant_then_exactly_the_web_tools(self):
        self.pm("squad", "update", "api", "--type", "research")
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertEqual(err.strip(), "pm: error: " + self.REFUSAL)
        ev = self.events("squad_launch_refused")
        self.assertEqual((ev[0]["data"]["squad"], ev[0]["data"]["type"],
                          ev[0]["data"]["missing"]),
                         ("api", "research", ["web"]))
        show = self.pj("squad", "show", "api")["type"]
        self.assertEqual(show["grants"], {"needed": ["web"], "granted": [],
                                          "missing": ["web"], "adds": []})
        self.assertIn("    tools: needs web; granted nothing; missing web",
                      self.pm("squad", "show", "api"))

        text = self.as_user("squad", "grant", "api", "web")
        self.assertEqual(text.strip(), "granted web access (WebFetch, "
                         "WebSearch) to squad api; its lead's launch and "
                         "resume add WebFetch, WebSearch to its tools")
        d = self.dry()
        # The same launch with the need mapped to no tool: every byte the
        # same but the two tools after pm's own in --tools and at the end
        # of --allowedTools.
        with mock.patch.dict(squad_grants.TOOLS, {"web": ()}):
            bare = self.dry()
        a, b = plain(d["argv"]), plain(bare["argv"])
        i = b.index("--tools")
        self.assertEqual(a[:i + 1], b[:i + 1])
        self.assertEqual(a[i + 1], b[i + 1] + ",WebFetch,WebSearch")
        self.assertEqual(a[i + 2:], b[i + 2:] + WEB)
        # Nothing else moves: model, turns, budget, scope.
        for flag in ("--model", "--max-turns", "--max-budget-usd"):
            if flag in b:
                self.assertEqual(opt(a, flag), opt(b, flag))
        self.assertEqual(self.pj("squad", "show", "api")["scope"], [])
        g = self.pj("squad", "show", "api")["type"]["grants"]
        self.assertEqual(g, {"needed": ["web"], "granted": ["web"],
                             "missing": [], "adds": WEB})
        self.assertIn("tools you granted it add WebFetch, WebSearch",
                      self.pm("squad", "launch", "api", "--dry-run"))
        self.assertIn("    tools: needs web; granted web; missing nothing "
                      "(the launch adds WebFetch, WebSearch)",
                      self.pm("squad", "show", "api"))

        # Revoked: refused again.
        text = self.as_user("squad", "grant", "api", "web", "--revoke")
        self.assertIn("revoked web access (WebFetch, WebSearch) for squad "
                      "api; its type research asks for it", text)
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn(self.REFUSAL, err)
        kinds = [e["data"]["tool"] for e in self.events("squad_grant")] + \
            [e["data"]["tool"] for e in self.events("squad_revoke")]
        self.assertEqual(kinds, ["web", "web"])
        log = self.pm("log", "--limit", "50")
        for kind in ("squad_grant", "squad_revoke", "squad_launch_refused"):
            self.assertIn(kind, log)

    def test_resume_refused_before_any_claim(self):
        """An existing research squad with a lead session: its resume is
        refused until the grant, before the running check or a claim."""
        self.pm("squad", "update", "api", "--type", "research",
                "--lead-session", "11111111-2222-3333-4444-555555555555")
        with mock.patch("pmtool.squad_runtime._claim") as claim, \
                mock.patch("pmtool.squad_runtime._refuse_if_running") as run:
            _, err = self.pfail("squad", "resume", "api")
            self.assertFalse(claim.called)
            self.assertFalse(run.called)
        self.assertIn(self.REFUSAL, err)
        self.as_user("squad", "grant", "api", "web")
        d = self.pj("squad", "resume", "api", "--dry-run")
        self.assertTrue(opt(d["argv"], "--tools").endswith(
            ",Agent,Skill,ListAgents,SendMessage,TaskStop,WebFetch,"
            "WebSearch"))
        self.assertEqual(allowed(d["argv"])[-2:], WEB)

    def test_grant_for_a_tool_not_needed_adds_nothing(self):
        self.pm("squad", "update", "api", "--type", "writing")
        before = self.dry()
        text = self.as_user("squad", "grant", "api", "web")
        self.assertIn("its type writing doesn't ask for it, so this adds "
                      "nothing", text)
        self.assertEqual(plain(self.dry()["argv"]), plain(before["argv"]))
        self.assertEqual(self.pj("squad", "show", "api")["type"]["grants"],
                         {"needed": [], "granted": ["web"], "missing": [],
                          "adds": []})

    def test_build_squad_unchanged(self):
        before = self.dry()
        self.assertNotIn("WebFetch", " ".join(before["argv"]))
        self.as_user("squad", "grant", "api", "web")
        self.assertEqual(plain(self.dry()["argv"]), plain(before["argv"]))
        self.assertEqual(
            opt(before["argv"], "--tools"),
            "Bash,Read,Write,Edit,Glob,Grep,Agent,Skill,ListAgents,"
            "SendMessage,TaskStop")

    def test_removed_squad_drops_its_grants(self):
        self.as_user("squad", "grant", "api", "web")
        self.pm("squad", "remove", "api")
        self.pm("squad", "add", "api", "--goal", "again")
        self.assertEqual(self.pj("squad", "show", "api")["type"]["grants"]
                         ["granted"], [])
        self.assertEqual(self.events("squad_revoke")[0]["data"]["why"],
                         "the squad was removed")

    def test_board_rows_carry_needed_granted_missing(self):
        self.pm("squad", "add", "docs", "--type", "research")
        conn = db.connect()
        try:
            rows = {r["name"]: r for r in squads.board_rows(conn, "demo", repo=self.repo)}
        finally:
            conn.close()
        t = rows["docs"]["type"]
        self.assertEqual(t["grants"], {"needed": ["web"], "granted": [],
                                       "missing": ["web"], "adds": []})
        self.assertEqual(t["acceptance"]["state"], "built in")
        self.assertEqual(rows["api"]["type"]["grants"]["needed"], [])


class SquadTypeAcceptTest(GrantCase):
    def test_accept_use_change_accept_again_withdraw(self):
        path = self.user_type()
        _, err = self.pfail("squad", "add", "g", "--type", "grant")
        self.assertIn("`pm squad type accept grant`", err)
        self.assertIn("not accepted", self.pm("squad", "type", "list"))
        out = self.as_user("squad", "type", "accept", "grant")
        with open(path) as f:
            whole = f.read().rstrip("\n")
        self.assertIn(whole, out)  # the whole file, raw for the user
        self.assertIn("  file: %s" % path, out)
        d1 = self.pj("squad", "type", "show", "grant")["digest"]
        self.assertIn("  digest: %s" % d1, out)
        self.assertIn("accepted squad type grant, digest %s, from user, in "
                      "project demo" % d1, out)
        self.assertIn("  accepted: you accepted this exact file",
                      self.pm("squad", "type", "show", "grant"))
        # Now usable: set, launched with its text, used for workers.
        self.pm("squad", "add", "g", "--goal", "Grant", "--type", "grant")
        d = self.pj("squad", "launch", "g", "--dry-run")
        self.assertIn("## Squad type: grant", opt(d["argv"],
                                                  "--append-system-prompt"))
        self.assertEqual(d["type"]["acceptance"],
                         {"state": "accepted", "digest": d1,
                          "accepted_digest": d1})
        self.pm("task", "add", "t1", "One", "--squad", "g")
        self.assertIn("## Squad type for workers: grant",
                      self.pm("squad", "type", "brief", "--task", "t1"))

        # The file changes: refused everywhere until accepted again.
        self.edit(path, "MKCHANGED")
        d2 = self.pj("squad", "type", "show", "grant")["digest"]
        self.assertNotEqual(d1, d2)
        _, err = self.pfail("squad", "launch", "g", "--dry-run")
        self.assertIn("and it changed since you accepted it (you accepted "
                      "digest %s; the file's digest is now %s): read it and "
                      "accept this version with `pm squad type accept "
                      "grant`, run by you in a terminal" % (d1, d2), err)
        _, err = self.pfail("squad", "type", "brief", "--task", "t1")
        self.assertIn("it changed since you accepted it", err)
        self.assertIn("changed since you accepted it: you accepted digest "
                      "%s" % d1, self.pm("squad", "type", "show", "grant"))
        self.assertIn("changed", self.pm("squad", "type", "list"))
        self.assertEqual(self.pj("squad", "show", "g")["type"]
                         ["acceptance"]["state"], "changed")
        # --digest of what the user read: refused when the file moved on.
        _, err = self.run_pm_as(USER, "squad", "type", "accept", "grant",
                                "--digest", d1)
        self.assertIn("the file of squad type grant changed: its digest is %s, "
                      "not %s; nothing was accepted" % (d2, d1), err)
        out = self.as_user("squad", "type", "accept", "grant", "--digest",
                           d2)
        self.assertIn("MKCHANGED", out)
        self.assertIn("(it replaces the version you accepted before, digest "
                      "%s)" % d1, out)
        self.assertIn("MKCHANGED", opt(self.pj("squad", "launch", "g",
                                               "--dry-run")["argv"],
                                       "--append-system-prompt"))
        # Withdrawn: refused again.
        self.as_user("squad", "type", "accept", "grant", "--withdraw")
        _, err = self.pfail("squad", "launch", "g", "--dry-run")
        self.assertIn("needs your acceptance of that exact file", err)
        acc = self.events("squad_type_accepted")
        self.assertEqual([(e["data"]["digest"], e["data"]["previous"])
                          for e in acc], [(d2, d1), (d1, None)])
        self.assertEqual(self.events("squad_type_withdrawn")[0]["data"]
                         ["digest"], d2)
        self.assertGreaterEqual(len(self.events("squad_launch_refused")), 2)

    def run_pm_as(self, env, *argv):
        with mock.patch.dict(os.environ, env):
            return self.pfail(*argv)

    def test_a_user_type_with_needs_web_needs_both(self):
        self.user_type("survey", "research")
        self.as_user("squad", "type", "accept", "survey")
        self.pm("squad", "update", "api", "--type", "survey")
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn("type survey of squad api asks for web access", err)
        self.as_user("squad", "grant", "api", "web")
        self.assertEqual(allowed(self.dry()["argv"])[-2:], WEB)

    def test_build_and_builtins_cannot_be_accepted(self):
        self.repo_type("build", "MKOVERRIDE")
        _, err = self.run_pm_as(USER, "squad", "type", "accept", "build")
        self.assertIn("pm always uses its own build for a squad of type "
                      "build", err)
        before = self.dry()
        self.assertNotIn("MKOVERRIDE", " ".join(before["argv"]))
        _, err = self.run_pm_as(USER, "squad", "type", "accept", "research")
        self.assertIn("squad type research is pm's built-in type: it ships "
                      "with pm and needs no acceptance", err)
        _, err = self.run_pm_as(USER, "squad", "type", "accept", "grant",
                                "--withdraw")
        self.assertIn("you haven't accepted squad type grant", err)

    def test_repository_override_accepted(self):
        self.pm("squad", "update", "api", "--type", "writing")
        self.repo_type("writing", "MKOVERRIDE")
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn("`pm squad type accept writing`", err)
        self.as_user("squad", "type", "accept", "writing")
        self.assertIn("MKOVERRIDE", opt(self.dry()["argv"],
                                        "--append-system-prompt"))


class AgentCannotGrantTest(GrantCase):
    """Every path an agent could take to accept a type or grant a tool."""

    def test_commands_refuse_every_agent(self):
        self.user_type()
        self.pm("squad", "update", "api", "--type", "research")
        for marker in AGENTS:
            env = dict(USER, **marker)  # the override never helps an agent
            with mock.patch.dict(os.environ, env):
                for argv in (("squad", "grant", "api", "web"),
                             ("squad", "grant", "api", "web", "--revoke"),
                             ("squad", "type", "accept", "grant"),
                             ("squad", "type", "accept", "grant",
                              "--withdraw")):
                    _, err = self.pfail(*argv)
                    self.assertIn("is the user's decision", err)
                    self.assertIn("so only you can do it (%s is set"
                                  % next(iter(marker)), err)
                    self.assertIn("Run `pm %s` yourself in a terminal"
                                  % " ".join(argv), err)
        self.assertEqual(self.events("squad_grant"), [])
        self.assertEqual(self.events("squad_type_accepted"), [])

    def test_no_terminal_and_no_override_is_refused(self):
        _, err = self.pfail("squad", "grant", "api", "web")
        self.assertIn("(stdin and stdout are not a terminal)", err)
        self.user_type()
        _, err = self.pfail("squad", "type", "accept", "grant")
        self.assertIn("`pm squad type accept grant` is the user's decision: "
                      "a squad type's text is instructions every lead and "
                      "worker of its squads follow, so only you can do it",
                      err)

    def test_prefs_cli_refuses_the_reserved_keys(self):
        path = self.user_type()
        with open(path, "rb") as f:
            from pmtool import squad_types
            digest = squad_types.digest(f.read())
        for key, value in (
                ("squads.grants.api", '["web"]'),
                ("squads.accepted.grant",
                 json.dumps({"digest": digest, "origin": "user",
                             "path": path}))):
            for argv in (("prefs", "set", key, value),
                         ("prefs", "set", key, value, "--global"),
                         ("prefs", "unset", key)):
                with mock.patch.dict(os.environ, USER):
                    _, err = self.pfail(*argv)
                self.assertIn("%s is reserved: which squad types you "
                              "accepted and which tools a squad may use are "
                              "changed only with `pm squad type accept "
                              "TYPE` and `pm squad grant SQUAD TOOL`, run by "
                              "you in a terminal" % key, err)
        self.pm("squad", "update", "api", "--type", "research")
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn("which you haven't granted", err)
        # A squad's type set to an unaccepted type through pm prefs: still
        # refused where it is used.
        self.pm("prefs", "set", "squad.api.type", "grant")
        _, err = self.pfail("squad", "launch", "api", "--dry-run")
        self.assertIn("needs your acceptance of that exact file", err)


class AgentCannotGrantOverHttpTest(ServerTestCase):
    def refused(self, body):
        """PUT /api/prefs with the board page's write token: 403."""
        resp, data = self.request("PUT", "/api/prefs", body=body)
        self.assertEqual(resp.status, 403, data)
        out = json.loads(data)
        self.assertEqual(out.get("field"), "key")
        return out["error"]

    def test_prefs_route_refuses_with_the_page_token(self):
        for key, value in (("squads.grants.api", ["web"]),
                           ("squads.accepted.grant", {"digest": "sha256:x"})):
            for scope, project in (("project", "alpha"), ("global", None)):
                body = {"scope": scope, "key": key, "value": value}
                if project:
                    body["project"] = project
                self.assertIn("%s is reserved" % key, self.refused(body))
            self.assertIn("is reserved", self.refused(
                {"scope": "project", "project": "alpha", "key": key,
                 "value": None}))
        conn = db.connect()
        try:
            n = conn.execute("SELECT count(*) FROM prefs WHERE key LIKE "
                             "'squads.%'").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(n, 0)


class SquadGrantWakeTest(WakeBase):
    """A message to a stopped research lead with no grant: the wake is
    refused with the grant sentence, the message stays unread, and the
    refusal is an event."""

    def test_wake_of_an_ungranted_research_lead_says_why(self):
        self.plan([[]])
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")  # marks it stopped
        self.user("squad", "update", "api", "--type", "research")
        self.user("squad", "say", "api", "Are you there?")
        self.wait_for(lambda: self.events("squad_wake"), what="the wake")
        self.wait_settled()
        v = json.loads(self.user("--json", "squad", "thread", "api",
                                 "--no-mark"))
        self.assertEqual(v["unread"]["lead"], 1)
        self.assertEqual(v["notices"][0]["kind"], "wake_failed")
        self.assertIn("asks for web access (WebFetch, WebSearch), which you "
                      "haven't granted to this squad: run `pm squad grant "
                      "api web`", v["notices"][0]["text"])
        self.assertEqual(len(self.records()), 1)  # no second lead
        self.assertTrue(self.events("squad_launch_refused"))
