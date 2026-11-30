"""README.md (for people) and README_AGENTS.md (the reference for agents)
stay complete and scannable. Together they:

* name every subcommand path of the real ``pm`` parser (``pm squad
  integrate``, ``pm run finish``, ...);
* have no Markdown table cell longer than 300 characters;
* mention every ``scripts/*.py`` / ``scripts/*.sh`` file and every file
  under ``docs/`` (a file inside a ``docs/`` subdirectory counts as
  mentioned when they name that directory, e.g. a folder of screenshots).

README.md stays a short overview: under ``MAX_README_LINES`` lines, no table
rows of ``pm`` commands or API routes, and a link to README_AGENTS.md near
the top and in its Docs section. Every relative link in either file points
at a file that exists, and an ``#anchor`` at one of that file's headings.

README_AGENTS.md is read as ``scripts/reference.py`` generates it from
``reference/`` (:func:`reference.agents_text`), so a branch's own rows
count before the file on disk is regenerated.
"""

import argparse
import os
import re
import sys
import unittest

from pmtool import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import reference  # noqa: E402
README = os.path.join(ROOT, "README.md")
AGENTS = os.path.join(ROOT, "README_AGENTS.md")
MAX_CELL = 300
MAX_README_LINES = 200


def read(path):
    """A file's text; README_AGENTS.md as generated from its fragments."""
    if os.path.abspath(path) == AGENTS:
        return reference.agents_text(ROOT)
    with open(path, encoding="utf-8") as f:
        return f.read()


def read_readme():
    """README.md and README_AGENTS.md together: the completeness checks
    look at both, so moving a line from one to the other keeps them
    passing."""
    return read(README) + "\n" + read(AGENTS)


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
        self.assertEqual(missing, [], "subcommands missing from README.md and README_AGENTS.md")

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
        self.assertEqual(missing, [], "scripts missing from README.md and README_AGENTS.md")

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
        self.assertEqual(missing, [], "docs files missing from README.md and README_AGENTS.md")


def prose_lines(text):
    """(line number, line) outside fenced code blocks, with inline code
    spans blanked out."""
    out, fenced = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            out.append((n, re.sub(r"`[^`]*`", "``", line)))
    return out


def anchors(text):
    """GitHub's anchors for every heading: lowercased, punctuation dropped,
    spaces as ``-``, a repeated one suffixed ``-1``, ``-2``..."""
    seen, out, fenced = {}, set(), False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        m = None if fenced else re.match(r"^#{1,6} (.*)$", line)
        if not m:
            continue
        a = re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-")
        n = seen.get(a, 0)
        seen[a] = n + 1
        out.add(a if n == 0 else "%s-%d" % (a, n))
    return out


def relative_links(text):
    """(line, target) for every Markdown link and HTML src/srcset that isn't
    a web or mail address."""
    out = []
    for n, line in prose_lines(text):
        targets = re.findall(r"\]\(([^)\s]+)\)", line)
        targets += re.findall(r'(?:src|srcset)="([^"]+)"', line)
        for t in targets:
            if not re.match(r"^[a-z]+:", t):
                out.append((n, t))
    return out


class ReadmeSplitTest(unittest.TestCase):
    """README.md is the short page for people; the reference lives in
    README_AGENTS.md and must not creep back."""

    def setUp(self):
        self.readme = read(README)
        self.agents = read(AGENTS)

    def test_readme_is_short(self):
        n = len(self.readme.splitlines())
        self.assertLessEqual(n, MAX_README_LINES, "README.md has %d lines: "
                             "move reference text to README_AGENTS.md" % n)

    def test_readme_has_no_command_or_api_tables(self):
        rows = [(n, line) for n, line in enumerate(self.readme.splitlines(), 1)
                if line.lstrip().startswith("|")
                and re.search(r"`(?:pm |/pm|(?:GET|POST|PUT|PATCH|DELETE) )"
                              r"|/api/", line)]
        self.assertEqual(rows, [], "README.md has command or API table rows: "
                         "they belong in README_AGENTS.md")

    def test_readme_links_to_agents_file(self):
        self.assertTrue(os.path.isfile(AGENTS))
        link = "](README_AGENTS.md)"
        top = "\n".join(self.readme.splitlines()[:10])
        self.assertIn(link, top, "README.md links to README_AGENTS.md "
                      "near the top")
        docs = self.readme.split("\n## Docs", 1)
        self.assertEqual(len(docs), 2, "README.md has a Docs section")
        self.assertIn(link, docs[1].split("\n## ", 1)[0])

    def test_agents_file_links_back(self):
        first = [l for l in self.agents.splitlines() if l.strip()][:3]
        self.assertIn("](README.md)", "\n".join(first))

    def test_relative_links_resolve(self):
        bad = []
        for path, text in ((README, self.readme), (AGENTS, self.agents)):
            name = os.path.basename(path)
            for n, target in relative_links(text):
                file, _, anchor = target.partition("#")
                full = os.path.join(ROOT, file) if file else path
                if not os.path.exists(full):
                    bad.append("%s:%d: %s (no such file)" % (name, n, target))
                elif anchor and full.endswith(".md") and \
                        anchor not in anchors(read(full)):
                    bad.append("%s:%d: %s (no such heading)"
                               % (name, n, target))
        self.assertEqual(bad, [])

    def test_link_helpers(self):
        self.assertEqual(anchors("## Git: review, test, merge, recover, gc\n"
                                 "### How `/pm` works\n## Docs\n## Docs\n"
                                 "```\n## not a heading\n```\n"),
                         {"git-review-test-merge-recover-gc", "how-pm-works",
                          "docs", "docs-1"})
        self.assertEqual(relative_links("[a](x.md#y) [b](https://e.com) "
                                        "`[c](no.md)`\n"), [(1, "x.md#y")])


class PasteForAgentTest(unittest.TestCase):
    """README.md, "Set it up with your agent": one block a person pastes
    into their agent (readme-paste-for-agent). It must stand on its own and
    agree with the Install section."""

    def setUp(self):
        with open(README, encoding="utf-8") as f:
            self.text = f.read()
        head = "## Set it up with your agent"
        self.assertEqual(self.text.count(head), 1)
        start = self.text.index(head)
        self.section = self.text[start:self.text.index("\n## ", start + 1)]

    def test_it_sits_before_the_features(self):
        self.assertLess(self.text.index("## Set it up with your agent"),
                        self.text.index("## Features"))

    def test_one_text_block_with_nothing_to_edit(self):
        blocks = re.findall(r"```(\w*)\n(.*?)```", self.section, re.S)
        self.assertEqual([lang for lang, _ in blocks], ["text"])
        body = blocks[0][1]
        self.assertLessEqual(len(body.strip().splitlines()), 15)
        for placeholder in ("<", "YOUR", "TODO", "path/to"):
            self.assertNotIn(placeholder, body)

    def test_it_agrees_with_the_install_section(self):
        install = self.text[self.text.index("## Install"):]
        url = re.search(r"git clone (\S+)", install).group(1)
        self.assertIn(url, self.section)
        self.assertIn("./install.sh", self.section)

    def test_the_commands_it_names_exist(self):
        from pmtool import cli
        parser = cli.build_parser([])
        for argv in (["home", "status"], ["serve", "--ensure"]):
            parser.parse_args(argv)
        self.assertIn("pm --version", self.section)
        self.assertIn("pm home status", self.section)
        self.assertIn("pm serve --ensure", self.section)

    def test_it_says_how_to_start(self):
        for words in ("/pm", "$pm", "new session", "README_AGENTS.md",
                      "skills/pm/SKILL.md", "Do not use sudo"):
            self.assertIn(words, self.section)


if __name__ == "__main__":
    unittest.main()
