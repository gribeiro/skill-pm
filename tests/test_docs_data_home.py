"""The docs say where the data lives now (qa-bug-storage-doc-guard-rule-
names-servicepm): the real home is ``~/.skillpm``; ``~/.servicepm`` and
``~/.claude/pm`` are older homes kept until migrated. History sections and
the changelog describe the past and are not checked here."""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class GuardRuleParagraph(unittest.TestCase):
    def paragraph(self):
        text = read("docs", "storage.md")
        start = text.index("**The rule, in one paragraph.**")
        return " ".join(text[start:text.index("\n\n", start)].split())

    def test_names_the_skillpm_home_first(self):
        para = self.paragraph()
        self.assertIn("A real home is `~/.skillpm`", para)
        self.assertIn("`~/.servicepm`", para)
        self.assertIn("`~/.claude/pm`", para)

    def test_names_the_skillpm_app_link_before_the_old_one(self):
        para = self.paragraph()
        self.assertIn("`~/.skillpm/app`", para)
        self.assertLess(para.index("`~/.skillpm/app`"),
                        para.index("`~/.servicepm/app`"))


class OlderHomesNamedTogether(unittest.TestCase):
    """A sentence about the move offered from an old home names both older
    homes, not only ``~/.claude/pm`` (the Settings > Data reference line)."""

    def test_settings_data_line(self):
        for doc in (("reference", "settings.md"), ("README_AGENTS.md",)):
            text = read(*doc)
            line = next(l for l in text.splitlines() if "**Data:**" in l)
            self.assertIn("`~/.servicepm`", line, doc)
            self.assertIn("`~/.skillpm`", line, doc)

    def test_db_spike_reproducing_names_every_real_store(self):
        text = read("docs", "db-spike.md")
        part = text[text.index("## Reproducing"):]
        first = re.split(r"\n\n", part, maxsplit=2)[1]
        for name in ("~/.skillpm/pm.db", "~/.servicepm/pm.db",
                     "~/.claude/pm/pm.db"):
            self.assertIn(name, first)


if __name__ == "__main__":
    unittest.main()
