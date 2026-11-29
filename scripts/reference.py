#!/usr/bin/env python3
"""README_AGENTS.md's shared tables and lists, assembled from fragments.

Every feature used to append rows to the same tables and lists of
README_AGENTS.md (the command tables, the JSON API table, the Docs and
Development lists...), so parallel branches touched the same lines. Now
those regions are generated: each feature writes its rows in a new file,
``reference/<task-slug>.md``, and this script puts every fragment's entries
into the regions, in a stated order. Prose stays hand-written in
README_AGENTS.md.

A **region** is a table or a bullet list of README_AGENTS.md headed by a
marker line (an HTML comment, invisible on GitHub)::

    <!-- generated: runs-and-stats.commands from reference/ by scripts/reference.py, 1a2b3c4d -->
    | command | does |
    |---|---|
    | `pm run list SLUG` | ... |

For a table the header and separator lines stay as written and the rows
after them are generated; for a list every item is (an item is its ``- ``
line and the indented lines under it). The 8 hex digits are a digest of
the generated lines, so a hand edit inside a region is caught.

A **fragment** (``reference/*.md`` but ``README.md``) holds entries for one
or more regions::

    ## runs-and-stats.commands

    410 | `pm run list SLUG` | a task's runs and their summary |

    ## docs.list

    125 - `docs/widgets.md`: what the widget feature decided.
      - an indented line under the item

``## <region>`` starts a region's entries; each entry is a sort key (a
number such as ``410`` or ``415.5``), one space, then the line exactly as
README_AGENTS.md shows it; indented lines under it belong to it. Blank
lines are ignored (they keep neighbouring entries apart for git, so two
branches editing neighbouring rows still merge). A region's lines are its
entries sorted by (key as a number, fragment file name, place in the
file): never by merge order. ``--list REGION`` prints the keys in use.

Usage:
    scripts/reference.py --check [--strict]   validate (scripts/check.sh)
    scripts/reference.py --write              regenerate README_AGENTS.md
    scripts/reference.py --list [REGION]      regions, or one region's keys
    scripts/reference.py --print              the generated README_AGENTS.md
    scripts/reference.py --diff               what --write would change

``--check`` fails on a fragment it can't read, an entry for a region that
doesn't exist, the same line twice in a region, or a region edited by hand
(its digest doesn't match). A README_AGENTS.md that is merely behind its
fragments (a branch added a fragment and didn't regenerate) passes, with a
note: feature branches leave the file alone, so that two of them never
touch the same lines, and ``pm merge`` regenerates it on the base branch
(project pref ``merge.regenerate``). ``--strict`` fails when it is behind
too. Tests that read README_AGENTS.md's text use :func:`agents_text`, the
generated text, so they see a branch's own rows. Standard library only.
"""

import argparse
import decimal
import difflib
import hashlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENTS = "README_AGENTS.md"
FRAGMENTS = "reference"
REGION_RE = re.compile(r"^[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*$")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*\.md$")
MARKER_RE = re.compile(
    r"^<!-- generated: (?P<region>\S+) from reference/ by "
    r"scripts/reference\.py, (?P<digest>[0-9a-f]{8}) -->$")
ENTRY_RE = re.compile(r"^(?P<key>\d+(?:\.\d+)?) (?P<text>\S.*)$")
SEPARATOR_RE = re.compile(r"^\|(?:\s*:?-+:?\s*\|)+\s*$")


def marker(region, digest):
    return ("<!-- generated: %s from reference/ by scripts/reference.py, "
            "%s -->" % (region, digest))


def digest(lines):
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()[:8]


class Problem(Exception):
    """A fragment or README_AGENTS.md this script can't use."""


# ---------------------------------------------------------------- README

class Region:
    """One generated region of README_AGENTS.md: ``kind`` is ``table`` or
    ``list``; ``lines[start:end]`` are its generated lines (after the
    marker, and for a table after its header and separator)."""

    def __init__(self, name, kind, marker_at, start, end, stored):
        self.name, self.kind = name, kind
        self.marker_at, self.start, self.end = marker_at, start, end
        self.stored = stored        # the digest on the marker line


def _is_item_line(line, first):
    if first or not line.startswith((" ", "\t")):
        return line.startswith("- ")
    return bool(line.strip())


def regions(lines):
    """``{name: Region}`` of README_AGENTS.md's ``lines``, in file order."""
    out, fenced = {}, False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if fenced or not line.startswith("<!-- generated:"):
            continue
        m = MARKER_RE.match(line)
        if not m:
            raise Problem("%s:%d: a marker line that isn't `%s`"
                          % (AGENTS, i + 1, marker("REGION", "DIGEST")))
        name = m.group("region")
        if name in out:
            raise Problem("%s:%d: region %s twice" % (AGENTS, i + 1, name))
        j = i + 1
        if j < len(lines) and lines[j].startswith("|"):
            if j + 1 >= len(lines) or not SEPARATOR_RE.match(lines[j + 1]):
                raise Problem("%s:%d: region %s: a table needs its header "
                              "and |---| lines right after the marker"
                              % (AGENTS, j + 1, name))
            start = end = j + 2
            while end < len(lines) and lines[end].startswith("|"):
                end += 1
            kind = "table"
        elif j < len(lines) and lines[j].startswith("- "):
            start = end = j
            while end < len(lines) and _is_item_line(lines[end], end == start):
                end += 1
            kind = "list"
        else:
            raise Problem("%s:%d: region %s: the marker must be followed by "
                          "a table or a '- ' list" % (AGENTS, i + 1, name))
        out[name] = Region(name, kind, i, start, end, m.group("digest"))
    return out


# ---------------------------------------------------------------- fragments

class Entry:
    def __init__(self, region, key, lines, fragment, index, line_no):
        self.region, self.key, self.lines = region, key, lines
        self.fragment, self.index, self.line_no = fragment, index, line_no

    def sort_key(self):
        return (decimal.Decimal(self.key), self.fragment, self.index)

    def where(self):
        return "%s/%s:%d" % (FRAGMENTS, self.fragment, self.line_no)


def fragment_files(root=ROOT):
    d = os.path.join(root, FRAGMENTS)
    if not os.path.isdir(d):
        return []
    return sorted(n for n in os.listdir(d)
                  if not n.startswith(".") and n != "README.md")


def parse_fragment(name, text):
    """The entries of one fragment, or Problem."""
    out, region, entry = [], None, None
    for n, line in enumerate(text.split("\n"), 1):
        where = "%s/%s:%d" % (FRAGMENTS, name, n)
        if not line.strip():
            continue
        if line.startswith("## "):
            region, entry = line[3:].strip(), None
            if not REGION_RE.match(region):
                raise Problem("%s: %r is not a region name" % (where, region))
            continue
        if line.startswith((" ", "\t")):
            if entry is None:
                raise Problem("%s: an indented line with no entry above it"
                              % where)
            entry.lines.append(line.rstrip())
            continue
        m = ENTRY_RE.match(line)
        if not m:
            raise Problem("%s: expected `## REGION`, or `KEY TEXT` (a number, "
                          "a space, the line as README_AGENTS.md shows it)"
                          % where)
        if region is None:
            raise Problem("%s: an entry before any `## REGION` line" % where)
        entry = Entry(region, m.group("key"), [m.group("text").rstrip()],
                      name, len(out), n)
        out.append(entry)
    return out


def load_entries(root=ROOT):
    """Every fragment's entries, or Problem."""
    out = []
    for name in fragment_files(root):
        path = os.path.join(root, FRAGMENTS, name)
        if not NAME_RE.match(name) or not os.path.isfile(path):
            raise Problem("%s/%s: a fragment is <name>.md (lowercase letters, "
                          "digits, - and _)" % (FRAGMENTS, name))
        with open(path, encoding="utf-8") as f:
            out.extend(parse_fragment(name, f.read()))
    return out


# ---------------------------------------------------------------- render

def region_lines(entries, region):
    """The generated lines of ``region`` (a Region) from ``entries``, or
    Problem (an entry of the wrong kind, a line twice)."""
    mine = sorted((e for e in entries if e.region == region.name),
                  key=Entry.sort_key)
    lines, seen = [], {}
    for e in mine:
        first = e.lines[0]
        if region.kind == "table" and not first.startswith("|"):
            raise Problem("%s: region %s is a table: the entry must be a "
                          "`| ... |` row" % (e.where(), region.name))
        if region.kind == "list" and not first.startswith("- "):
            raise Problem("%s: region %s is a list: the entry must start "
                          "with `- `" % (e.where(), region.name))
        if first in seen:
            raise Problem("%s: the same line is in region %s at %s already"
                          % (e.where(), region.name, seen[first]))
        seen[first] = e.where()
        lines.extend(e.lines)
    return lines


def generate(text, entries):
    """``(generated text, report)`` of README_AGENTS.md ``text``:
    ``report`` is ``{"hand_edited": [names], "behind": [names]}``. Raises
    Problem for an entry no region takes."""
    lines = text.split("\n")
    regs = regions(lines)
    unknown = sorted({(e.region, e.where()) for e in entries
                      if e.region not in regs})
    if unknown:
        raise Problem("%s: no region %s in %s (regions: %s)"
                      % (unknown[0][1], unknown[0][0], AGENTS,
                         ", ".join(regs) or "none"))
    report = {"hand_edited": [], "behind": []}
    out, at = [], 0
    for r in regs.values():
        have = lines[r.start:r.end]
        want = region_lines(entries, r)
        if digest(have) != r.stored:
            report["hand_edited"].append(r.name)
        if have != want:
            report["behind"].append(r.name)
        out.extend(lines[at:r.marker_at])
        out.append(marker(r.name, digest(want)))
        out.extend(lines[r.marker_at + 1:r.start])
        out.extend(want)
        at = r.end
    out.extend(lines[at:])
    return "\n".join(out), report


def read_agents(root=ROOT):
    with open(os.path.join(root, AGENTS), encoding="utf-8") as f:
        return f.read()


def agents_text(root=ROOT):
    """README_AGENTS.md as generated from this checkout's fragments: what
    tests that check its text read, so a branch's own rows count before
    the file is regenerated. Raises Problem for a broken fragment."""
    return generate(read_agents(root), load_entries(root))[0]


# ---------------------------------------------------------------- commands

def _hand_edit_message(names):
    return ("%s: edited by hand inside the generated region(s) %s: put the "
            "change in a reference/ fragment instead (see reference/README.md)"
            ", or regenerate with --write --force to drop it"
            % (AGENTS, ", ".join(names)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--write", action="store_true")
    g.add_argument("--print", action="store_true", dest="print_")
    g.add_argument("--diff", action="store_true")
    g.add_argument("--list", nargs="?", const="", metavar="REGION")
    ap.add_argument("--strict", action="store_true",
                    help="--check: fail when README_AGENTS.md is behind too")
    ap.add_argument("--force", action="store_true",
                    help="--write: overwrite a region edited by hand")
    ap.add_argument("--root", default=ROOT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        text = read_agents(args.root)
        entries = load_entries(args.root)
        new, report = generate(text, entries)
    except Problem as e:
        print("reference: %s" % e, file=sys.stderr)
        return 1
    if args.list is not None:
        regs = regions(text.split("\n"))
        if not args.list:
            for r in regs.values():
                n = sum(1 for e in entries if e.region == r.name)
                print("%-34s %-5s %3d entries" % (r.name, r.kind, n))
            return 0
        if args.list not in regs:
            print("reference: no region %s" % args.list, file=sys.stderr)
            return 1
        for e in sorted((e for e in entries if e.region == args.list),
                        key=Entry.sort_key):
            print("%8s  %-34s %s" % (e.key, e.fragment, e.lines[0][:70]))
        return 0
    if args.print_:
        sys.stdout.write(new)
        return 0
    if args.diff:
        sys.stdout.writelines(difflib.unified_diff(
            text.splitlines(True), new.splitlines(True), AGENTS,
            AGENTS + " (generated)"))
        return 0
    if args.write:
        if report["hand_edited"] and not args.force:
            print("reference: " + _hand_edit_message(report["hand_edited"]),
                  file=sys.stderr)
            return 1
        if new == text:
            print("%s is current (%d entries)" % (AGENTS, len(entries)))
            return 0
        with open(os.path.join(args.root, AGENTS), "w", encoding="utf-8") as f:
            f.write(new)
        print("wrote %s: %s" % (AGENTS, ", ".join(report["behind"])
                                or "markers"))
        return 0
    # --check
    if report["hand_edited"]:
        print("reference: " + _hand_edit_message(report["hand_edited"]),
              file=sys.stderr)
        return 1
    if report["behind"]:
        note = ("%s is behind reference/ in %s; `scripts/reference.py "
                "--write` regenerates it (pm merge does on the base branch: "
                "leave it alone on a feature branch)"
                % (AGENTS, ", ".join(report["behind"])))
        if args.strict:
            print("reference: " + note, file=sys.stderr)
            return 1
        print("note: " + note)
    print("%d reference fragment(s), %d entries ok"
          % (len(fragment_files(args.root)), len(entries)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
