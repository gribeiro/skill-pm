#!/usr/bin/env python3
"""List the repo paths a doc names (in backticks or links) and whether each
exists: python3 scripts/qa/s11_cli_docpaths.py docs/plugins/design.md
Read-only; used by qa-s11-cli for plugins-doc-freeze."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
TOP = ("pmtool/", "tests/", "docs/", "scripts/", "examples/", "skills/",
       "bin/", "changes/")
TOKEN = re.compile(r"`([^`\s]+)`|\]\(([^)\s#]+)")


def named_paths(text):
    """(line number, path) for every token that starts at a top-level repo
    folder or is a top-level file (README.md, CHANGELOG.md)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in TOKEN.finditer(line):
            tok = (m.group(1) or m.group(2)).rstrip(".,;:)")
            tok = tok.split("::")[0]
            if tok.startswith(TOP) or tok in ("README.md", "CHANGELOG.md"):
                out.append((n, tok))
    return out


def exists(tok, doc_dir):
    tok = tok.rstrip("/")
    if any(c in tok for c in "*<>[]{}"):
        # a pattern (pmtool/plugins/builtin/<name>/): its fixed prefix
        tok = re.split(r"[*<>\[\]{}]", tok)[0].rstrip("/")
    return os.path.exists(os.path.join(ROOT, tok)) or os.path.exists(
        os.path.join(doc_dir, tok))


def main(argv):
    for doc in argv or ["docs/plugins/design.md"]:
        path = os.path.join(ROOT, doc)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for n, tok in named_paths(text):
            ok = exists(tok, os.path.dirname(path))
            print("%s %s:%d %s" % ("ok  " if ok else "MISS", doc, n, tok))


if __name__ == "__main__":
    main(sys.argv[1:])
