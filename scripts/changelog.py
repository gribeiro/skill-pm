#!/usr/bin/env python3
"""Changelog fragments: one file per change, collected into CHANGELOG.md.

Each branch adds its entry as a new file, ``changes/<slug>.md``, instead of
appending to CHANGELOG.md, so parallel branches never conflict there. A
fragment holds one or more Markdown bullets (``- ...``, continuation lines
indented by two spaces). An optional first line ``section: Removed`` files
the bullets under that ``### Removed`` heading of ``[Unreleased]`` instead
of the main list.

Usage:
    scripts/changelog.py check      validate every fragment (scripts/check.sh)
    scripts/changelog.py preview    print [Unreleased] with the fragments in
    scripts/changelog.py collect    write them into CHANGELOG.md and delete
                                    the fragment files
    scripts/changelog.py collect --version X.Y.Z [--date YYYY-MM-DD]
                                    the same, then move everything under
                                    [Unreleased] into a new ``## [X.Y.Z] -
                                    DATE`` section (scripts/release.py)

Fragments go in file-name order (sorted), after the existing bullets. In a
released section the main list (fragments without a ``section:`` line)
is filed under ``### Added``, and the sections go in :data:`ORDER`.
Standard library only.
"""

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHANGES = os.path.join(ROOT, "changes")
CHANGELOG = os.path.join(ROOT, "CHANGELOG.md")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*\.md$")
SECTION_RE = re.compile(r"^section:\s*([A-Z][A-Za-z ]*)\s*$")
UNRELEASED = "## [Unreleased]"


def fragment_files(changes=CHANGES):
    if not os.path.isdir(changes):
        return []
    return sorted(n for n in os.listdir(changes)
                  if not n.startswith(".") and n != "README.md")


def parse(text):
    """(section or None, [bullet lines]) of one fragment; ValueError if
    it isn't a list of bullets."""
    lines = [ln.rstrip() for ln in text.strip("\n").splitlines()]
    section = None
    if lines and SECTION_RE.match(lines[0]):
        section = SECTION_RE.match(lines[0]).group(1).strip()
        lines = lines[1:]
    while lines and not lines[0]:
        lines.pop(0)
    if not lines:
        raise ValueError("no bullet")
    for n, ln in enumerate(lines, 1):
        if n == 1 and not ln.startswith("- "):
            raise ValueError("must start with a '- ' bullet")
        if ln and not (ln.startswith("- ") or ln.startswith("  ")):
            raise ValueError("line %d: not a bullet ('- ') or an indented "
                             "continuation" % n)
        if not ln:
            raise ValueError("line %d: blank line inside the fragment" % n)
    return section, lines


def check(changes=CHANGES):
    """A list of problems (empty when every fragment is fine)."""
    problems = []
    for name in fragment_files(changes):
        path = os.path.join(changes, name)
        if not NAME_RE.match(name) or not os.path.isfile(path):
            problems.append("%s: name must be <slug>.md (lowercase letters, "
                            "digits and dashes)" % name)
            continue
        with open(path, encoding="utf-8") as f:
            try:
                parse(f.read())
            except ValueError as e:
                problems.append("changes/%s: %s" % (name, e))
    return problems


def merged(changelog_text, fragments):
    """CHANGELOG text with ``fragments`` [(section, lines)] filed under
    [Unreleased]: the main list first, then ``### <section>`` lists."""
    lines = changelog_text.split("\n")
    try:
        start = lines.index(UNRELEASED)
    except ValueError:
        raise SystemExit("CHANGELOG.md has no %r heading" % UNRELEASED)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    for section, body in fragments:
        if section is None:
            first = next((i for i in range(start + 1, end)
                          if lines[i].startswith("### ")), end)
            at = _list_end(lines, start, first)
        else:
            head = "### " + section
            if head in lines[start:end]:
                h = lines.index(head, start, end)
                nxt = next((i for i in range(h + 1, end)
                            if lines[i].startswith("### ")), end)
                at = _list_end(lines, h, nxt)
            else:
                at = _list_end(lines, start, end)
                body = ["", head, ""] + body
        lines[at:at] = body
        end += len(body)
    return "\n".join(lines)


def _list_end(lines, head, stop):
    """Index just after the last non-blank line in (head, stop)."""
    at = stop
    while at - 1 > head and not lines[at - 1].strip():
        at -= 1
    return at


def load(changes=CHANGES):
    out = []
    for name in fragment_files(changes):
        with open(os.path.join(changes, name), encoding="utf-8") as f:
            out.append(parse(f.read()))
    return out


# ---------------------------------------------------------------- releases

# The main list (no ``section:`` line) is filed under this heading when a
# version is released.
DEFAULT_SECTION = "Added"
# Section order in a released version (Keep a Changelog's, with Breaking
# first); any other section follows these, in name order.
ORDER = ("Breaking", "Added", "Changed", "Deprecated", "Removed", "Fixed",
         "Security", "Docs")
VERSION_HEAD_RE = re.compile(r"^## \[([^\]]+)\]")


def unreleased(changelog_text):
    """The [Unreleased] part of ``changelog_text`` as ``(intro, sections)``:
    ``intro`` the prose lines before the first bullet or heading (kept in
    [Unreleased] at a release), ``sections`` {name or None: [items]}, each
    item a bullet's lines (continuations included)."""
    lines = changelog_text.split("\n")
    try:
        start = lines.index(UNRELEASED)
    except ValueError:
        raise SystemExit("CHANGELOG.md has no %r heading" % UNRELEASED)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    intro, sections, current = [], {}, None
    seen_item = False
    for ln in lines[start + 1:end]:
        if ln.startswith("### "):
            current = ln[4:].strip()
            sections.setdefault(current, [])
            seen_item = True
        elif not ln.strip():
            continue
        elif ln.startswith("- "):
            sections.setdefault(current, []).append([ln])
            seen_item = True
        elif ln.startswith((" ", "\t")) and sections.get(current):
            sections[current][-1].append(ln)
        elif not seen_item:
            intro.append(ln)
        else:  # prose inside a section: keep it there, as its own item
            sections.setdefault(current, []).append([ln])
    return intro, {k: v for k, v in sections.items() if v}


def released_sections(sections):
    """``sections`` as they read in a released version: [(name, items)] in
    :data:`ORDER`, the main list under :data:`DEFAULT_SECTION`."""
    merged_ = {}
    for name, items in sections.items():
        merged_.setdefault(name or DEFAULT_SECTION, []).extend(items)
    known = [n for n in ORDER if n in merged_]
    rest = sorted(n for n in merged_ if n not in ORDER)
    return [(n, merged_[n]) for n in known + rest]


def release(changelog_text, version, date):
    """``(new text, section text)``: everything under [Unreleased] moved
    into a new ``## [version] - date`` section right below it, [Unreleased]
    left with its intro only. The section starts with one line counting
    the changes; with none it says there are no notable changes."""
    if any(VERSION_HEAD_RE.match(ln) and VERSION_HEAD_RE.match(ln).group(1)
           == version for ln in changelog_text.split("\n")):
        raise SystemExit("CHANGELOG.md already has a %s section" % version)
    intro, sections = unreleased(changelog_text)
    out = ["## [%s] - %s" % (version, date), ""]
    secs = released_sections(sections)
    total = sum(len(items) for _, items in secs)
    if not total:
        out += ["No notable changes.", ""]
    else:
        counts = ", ".join("%d %s" % (len(items), name.lower())
                           for name, items in secs)
        out += ["%d change%s: %s." % (total, "" if total == 1 else "s",
                                      counts), ""]
    for name, items in secs:
        out += ["### " + name, ""]
        for item in items:
            out += item
        out.append("")
    section = "\n".join(out).rstrip("\n") + "\n"
    lines = changelog_text.split("\n")
    start = lines.index(UNRELEASED)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("## ")), len(lines))
    head = [UNRELEASED, ""] + (intro + [""] if intro else [])
    new = lines[:start] + head + section.split("\n") + lines[end:]
    text = "\n".join(new)
    if not text.endswith("\n"):
        text += "\n"
    return text, section


def entry(slug, root=ROOT):
    """A change's changelog text: its fragment ``changes/<slug>.md`` while
    it waits for a release, else the whole CHANGELOG.md, where a release
    moved it. For tests that check what a feature's entry says, so they
    keep passing after a release."""
    path = os.path.join(root, "changes", slug + ".md")
    if not os.path.isfile(path):
        path = os.path.join(root, "CHANGELOG.md")
    with open(path, encoding="utf-8") as f:
        return f.read()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("check", "preview", "collect"))
    ap.add_argument("--version", help="collect: release the result as "
                    "this version (a new dated section)")
    ap.add_argument("--date", help="with --version: the section's date "
                    "(default: today, YYYY-MM-DD)")
    ap.add_argument("--changes", default=CHANGES, help=argparse.SUPPRESS)
    ap.add_argument("--changelog", default=CHANGELOG, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    problems = check(args.changes)
    if problems:
        for p in problems:
            print("changelog: " + p, file=sys.stderr)
        return 1
    if args.action == "check":
        print("%d changelog fragment(s) ok" % len(fragment_files(args.changes)))
        return 0
    with open(args.changelog, encoding="utf-8") as f:
        text = merged(f.read(), load(args.changes))
    if args.action == "preview":
        start = text.index(UNRELEASED)
        nxt = text.find("\n## ", start + 1)
        print(text[start:nxt if nxt >= 0 else None].rstrip())
        return 0
    if args.version:
        import datetime
        text, _ = release(text, args.version,
                          args.date or datetime.date.today().isoformat())
    with open(args.changelog, "w", encoding="utf-8") as f:
        f.write(text)
    for name in fragment_files(args.changes):
        os.remove(os.path.join(args.changes, name))
    print("collected into %s" % os.path.relpath(args.changelog, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
