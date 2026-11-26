"""README.md stays complete and scannable.

* every subcommand path of the real ``pm`` parser (``pm squad integrate``,
  ``pm run finish``, ...) is named in the README;
* no Markdown table cell is longer than 300 characters;
* every ``scripts/*.py`` / ``scripts/*.sh`` file and every file under
  ``docs/`` is mentioned (a file inside a ``docs/`` subdirectory counts as
  mentioned when the README names that directory, e.g. a folder of
  screenshots).
"""

import argparse
import os
import re
import unittest

from pmtool import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(ROOT, "README.md")
MAX_CELL = 300


def read_readme():
    with open(README, encoding="utf-8") as f:
        return f.read()


def subcommand_paths(parser, prefix=("pm",)):
    """Every subcommand path under ``parser``, e.g. ("pm", "squad", "ps")."""
    out = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                path = prefix + (name,)
                out.append(path)
                out.extend(subcommand_paths(sub, path))
    return out


def table_cells(text):
    """(line number, cell text) for every cell of every Markdown table row.

    A table row is a line starting with ``|``; ``\\|`` inside a cell is an
    escaped pipe, not a separator. Fenced code blocks are skipped.
    """
    cells, fenced = [], False
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not s.startswith("|"):
            continue
        body = s[1:-1] if s.endswith("|") and not s.endswith("\\|") else s[1:]
        for cell in re.split(r"(?<!\\)\|", body):
            cells.append((n, cell.strip()))
    return cells


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.text = read_readme()

    def test_every_subcommand_is_named(self):
        paths = subcommand_paths(cli.build_parser())
        self.assertIn(("pm", "squad", "integrate"), paths)  # walked nested
        missing = [" ".join(p) for p in paths
                   if not re.search(r"(?<![\w-])%s(?![\w-])"
                                    % re.escape(" ".join(p)), self.text)]
        self.assertEqual(missing, [], "subcommands missing from README.md")

    def test_table_cells_are_short(self):
        cells = table_cells(self.text)
        self.assertTrue(cells, "no tables found")
        long = ["line %d: %d chars: %s..." % (n, len(c), c[:60])
                for n, c in cells if len(c) > MAX_CELL]
        self.assertEqual(long, [], "table cells over %d characters" % MAX_CELL)

    def test_cell_parser_handles_escaped_pipes(self):
        cells = table_cells("| `a\\|b` | c |\n```\n| skipped |\n```\n")
        self.assertEqual([c for _, c in cells], ["`a\\|b`", "c"])

    def test_scripts_are_mentioned(self):
        scripts = sorted(n for n in os.listdir(os.path.join(ROOT, "scripts"))
                         if n.endswith((".py", ".sh")))
        self.assertTrue(scripts)
        missing = ["scripts/" + n for n in scripts
                   if "scripts/" + n not in self.text]
        self.assertEqual(missing, [], "scripts missing from README.md")

    def test_docs_are_mentioned(self):
        docs = os.path.join(ROOT, "docs")
        missing = []
        for dirpath, dirnames, filenames in os.walk(docs):
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(".") and d != "__pycache__"]
            for name in filenames:
                if name.startswith("."):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, name), ROOT)
                rel = rel.replace(os.sep, "/")
                parts = rel.split("/")
                # The file itself, or a directory containing it below docs/.
                names = [rel] + ["/".join(parts[:i]) + "/"
                                 for i in range(2, len(parts))]
                if not any(n in self.text for n in names):
                    missing.append(rel)
        self.assertEqual(missing, [], "docs files missing from README.md")


if __name__ == "__main__":
    unittest.main()
