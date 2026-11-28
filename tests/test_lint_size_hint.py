"""``pm task lint`` suggests a size for a task without one, as a line that
changes nothing and never fails the lint (docs/routing.md, Task size)."""

import json
import unittest

from pmtool import db
from tests.test_hosts import Base


class LintSizeHint(Base):
    def lint(self, *argv):
        return self.run_as("user", "task", "lint", *argv)

    def test_suggestion_line_and_json(self):
        db.add_task(self.conn, "demo", "small", "Small",
                    detail="Add it. Done when the test passes.")
        db.add_task(self.conn, "demo", "sized", "Sized",
                    detail="Add it. Done when the test passes.")
        db.update_task(self.conn, "demo", "sized", size="L")
        big = "x" * 3100 + "\nDone when the test passes."
        db.add_task(self.conn, "demo", "big", "Big", detail=big)
        before = {t["slug"]: (t["size"], t["updated"])
                  for t in db.list_tasks(self.conn, "demo")}
        rc, out, err = self.lint("small", "sized", "big")
        self.assertEqual(rc, 0, err)  # a suggestion never fails the lint
        lines = out.strip().splitlines()
        self.assertEqual(lines[-1], "3 tasks OK: each has a done definition "
                         "and no unfilled blanks")
        self.assertIn("small: no size (suggested S from detail 34 "
                      "characters, 0 sub-tasks, 0 files named; a suggestion "
                      "only, set it with pm task update small --size S)",
                      lines)
        self.assertTrue(any(l.startswith("big: no size (suggested L from "
                                         "detail 3,127 characters")
                            for l in lines), lines)
        self.assertFalse(any(l.startswith("sized:") for l in lines))
        rc, out, _ = self.run_as("user", "--json", "task", "lint", "small",
                                 "sized")
        by = {r["slug"]: r for r in json.loads(out)["tasks"]}
        self.assertEqual(by["small"]["suggested_size"]["size"], "S")
        self.assertIsNone(by["sized"]["suggested_size"])
        after = {t["slug"]: (t["size"], t["updated"])
                 for t in db.list_tasks(self.conn, "demo")}
        self.assertEqual(before, after)  # nothing changed

    def test_with_problems_still_exit_1(self):
        db.add_task(self.conn, "demo", "vague", "Vague", detail="Nicer.")
        rc, out, _ = self.lint("vague")
        self.assertEqual(rc, 1)
        self.assertIn("vague: no done definition", out)
        self.assertIn("vague: no size (suggested S", out)
        self.assertTrue(out.strip().splitlines()[-1].startswith(
            "1 of 1 task needs"))  # the summary stays last


if __name__ == "__main__":
    unittest.main()
