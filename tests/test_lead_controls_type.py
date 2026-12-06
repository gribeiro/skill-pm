"""Start and Resume know the squad's type before the click
(lead-controls-know-the-type; docs/design/squads.md section 19).

A squad whose type pm can't use (not accepted, changed since it was
accepted, broken) or that asks for a tool the squad wasn't granted is
refused by the launch (pmtool/squad_type_use.py ``for_launch``). The
squads rows now say so first: ``lead_controls.type_refusal`` ``{reason,
why, missing}`` from the row's own ``type`` (no read of its own), and
``can_start``/``can_resume`` false; the page shows the button disabled
with the type's line as its reason. The routes still refuse it
themselves, unchanged. A message to such a stopped lead: the wake is
refused, and the row's "Can't be woken" sentence names the grant.

Nothing real is started (the scripted fake lead of
tests/test_squad_reach.py, files and rows of tests/test_squads_page_data.py).
"""

import os
import unittest

from pmtool import db, squad_actions, squad_grants, squad_type_use, squad_types
from tests.test_squad_actions import BoardActionCase
from tests.test_squads_page_data import P, PageDataCase

OWN = """---
description: A type of the user's
delivers: document
review: checklist
---
## Lead

Lead text.

## Worker

Worker text.

## Done when

- Done.
"""


class TypeRefusalTest(unittest.TestCase):
    def test_from_the_rows_type_alone(self):
        f = squad_actions.type_refusal
        self.assertIsNone(f("a", None))
        self.assertIsNone(f("a", {"name": "build", "usable": True,
                                  "grants": {"missing": []}}))
        self.assertEqual(f("a", {"name": "event", "usable": False,
                                 "digest": "sha256:1", "problem": "not ok"}),
                         {"reason": "type", "why": "not ok", "missing": []})
        self.assertEqual(f("a", {"name": "mine", "usable": None, "problem": "unknown"}),
                         {"reason": "type_unknown", "why": "unknown", "missing": []})
        got = f("a", {"name": "research", "usable": True,
                      "grants": {"missing": ["web"]}})
        self.assertEqual((got["reason"], got["missing"]), ("grant", ["web"]))
        self.assertEqual(got["why"], squad_grants.missing_sentence(
            "a", "research", ["web"]))


class RowsTypeRefusalTest(PageDataCase):
    def test_each_case_in_the_rows(self):
        os.makedirs(squad_types.user_dir(), exist_ok=True)
        with open(os.path.join(squad_types.user_dir(), "event.md"), "w",
                  encoding="utf-8") as f:
            f.write(OWN)
        for name, kind, tools in (("plain", None, []),
                                  ("web", "research", []),
                                  ("survey", "research", ["web"]),
                                  ("party", "event", []),
                                  ("handbook", "handbook", [])):
            self.squad(name, (name + "-1", "backlog"))
            if kind:
                squad_type_use.set_type(self.conn, P, name, kind)
            if tools:
                squad_grants.set_grants(self.conn, P, name, tools,
                                        "squad_grant", tools[0])
        db.log_event(self.conn, P, "project", data={"repo": self.make_repo(P)})
        self.lead("web", exit={})       # ran once: Resume is its action
        rows = self.api_rows()
        c = {n: rows[n]["lead_controls"] for n in
             ("plain", "web", "survey", "party", "handbook")}
        for n in ("plain", "survey"):
            self.assertIsNone(c[n]["type_refusal"], n)
            self.assertTrue(c[n]["can_start"], n)
        self.assertEqual(c["handbook"]["type_refusal"]["reason"], "type")
        self.assertFalse(c["handbook"]["can_start"])
        web = c["web"]["type_refusal"]
        self.assertEqual((web["reason"], web["missing"]), ("grant", ["web"]))
        self.assertIn("`pm squad grant web web`", web["why"])
        self.assertEqual((c["web"]["can_start"], c["web"]["can_resume"]),
                         (False, False))
        self.assertEqual(rows["web"]["lead"]["state"], "has_work")
        party = c["party"]["type_refusal"]
        self.assertEqual(party["reason"], "type")
        self.assertEqual(party["why"], rows["party"]["type"]["problem"])
        self.assertIn("pm squad type accept event", party["why"])
        self.assertFalse(c["party"]["can_start"])
        # Stop is not about the type.
        self.assertEqual(c["web"]["can_stop"], c["plain"]["can_stop"])


class TypeRefusedFromTheBoardTest(BoardActionCase):
    def test_the_route_still_refuses_it_and_nothing_starts(self):
        squad_type_use.set_type(self.conn(), "demo", "api", "research")
        self.plan([[{"wait_file": self.flag("go")}]])
        self.assertIsNotNone(self.row()["lead_controls"]["type_refusal"])
        status, out = self.call("start")
        self.assertIn(status, (202, 409), out)
        a = self.outcome()
        self.assertIs(a["ok"], False, a)
        self.assertIn("asks for web access", a["why"])
        self.assertEqual(self.records(), [])

    def test_a_message_to_its_stopped_lead_says_why_on_the_row(self):
        self.plan([[]])
        self.launch()
        self.wait_settled()
        self.user("squad", "ps")   # ended by itself: a message wakes it
        squad_type_use.set_type(self.conn(), "demo", "api", "research")
        st, d = self.call("messages", {"body": "Look at the footer"})
        self.assertEqual(st, 201, d)
        self.assertIn(d["lead"], ("waking", "unreachable"))
        self.wait_for(lambda: self.events("squad_wake"), 60, "the wake's report")
        self.wait_settled()
        ev = self.events("squad_wake")[-1]
        self.assertFalse(ev["data"]["ok"])
        self.assertIn("pm squad grant api web", ev["data"]["why"])
        row = self.row()
        self.assertEqual(row["lead"]["state"], "unreachable")
        self.assertEqual(
            row["wake_failed"]["why"],
            "type research of squad api asks for web access (WebFetch, "
            "WebSearch), which you haven't granted to this squad")
        self.assertEqual(row["lead_controls"]["type_refusal"]["reason"],
                         "grant")
        self.assertEqual(len(self.records()), 1)   # only the first run


if __name__ == "__main__":
    unittest.main()
