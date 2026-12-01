"""Finds where user-facing text says "Claude" (any case), for
``tests/test_host_neutral_wording.py``.

The PM skill runs in Claude Code, Codex and Antigravity, so user-facing
text says "host" (or names all three) unless it is really about Claude
Code or the ``claude`` program. A *hit* is one place that says the word:
``(file, line number, text)``, where text is the line (Markdown, the
board's files) or the whole string literal (Python). Names that can't
change are not hits (``NAMES`` below: environment variables, paths, the
repository's folder, the host key ``claude-code``, Claude model ids).

Sources (``sources()``): ``skills/pm/SKILL.md``, ``README.md``,
``README_AGENTS.md`` outside its generated regions (those come from
``reference/``, scanned instead), ``reference/*.md``, ``docs/**/*.md``
but ``docs/qa`` (the QA squad's), the board's ``pmtool/static`` (``.js``,
``.html``) and every string literal with a space in it under ``pmtool/``
(help text, errors, refusals, prompts; a string with no space is a name,
an argument or a key). Standard library only."""

import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WORD = re.compile(r"claude", re.IGNORECASE)

# Names that stay whatever the host: removed from the text before looking.
NAMES = re.compile(
    r"\b(?:[A-Z]+_)*CLAUDE(?:CODE|_[A-Z_]+)\b"   # CLAUDECODE, CLAUDE_PID,
                                                # PM_CLAUDE_BIN
    r"|\bCLAUDE\.md\b"
    r"|\.claude\b"                       # ~/.claude/..., .claude/settings
    r"|\bclaude-pm\b"                    # the repository's folder
    r"|\bclaude\.(?:ai|com)\b"           # web addresses
    r"|\bclaude[-_]code\b"               # the host key (--host claude-code)
    r"|\bclaude-(?:opus|sonnet|haiku|fable)[\w.-]*"   # model ids
    r"|--claude\b"                       # install.sh's host flag
    r"|\b[a-z]+_claude\b|\bclaude_[a-z_]+\b"   # keys: no_claude, ...
)

# "Claude Code" next to the other two hosts names all three: allowed when
# Codex and Antigravity are in the same line or string, or the lines
# either side of it (Markdown is wrapped).
ALL_THREE = re.compile(r"\bClaude Code\b")

DOC_SKIP = (os.path.join("docs", "qa") + os.sep,)


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def says_claude(text, around=None):
    """Whether ``text`` says the word, leaving out ``NAMES`` and, when
    ``around`` (the text with its neighbours) names Codex and Antigravity,
    "Claude Code"."""
    text = NAMES.sub("", text)
    around = text if around is None else around
    if "Codex" in around and "Antigravity" in around:
        text = ALL_THREE.sub("", text)
    return bool(WORD.search(text))


def _walk(top, exts, skip=()):
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, top)):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            r = os.path.relpath(path, ROOT)
            if name.endswith(exts) and not r.startswith(skip):
                yield path


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _line_hits(path, skip_lines=()):
    lines = _read(path).splitlines()
    comments = path.endswith(".js")
    for i, line in enumerate(lines):
        if i + 1 in skip_lines:
            continue
        if comments and line.lstrip().startswith(("//", "/*", "*")):
            continue        # a code comment, not shown to anyone
        around = " ".join(lines[max(i - 1, 0):i + 2])
        if says_claude(line, around):
            yield rel(path), i + 1, line


def _generated_lines():
    """Line numbers (1-based) of README_AGENTS.md's generated regions."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import reference
    finally:
        sys.path.pop(0)
    lines = _read(os.path.join(ROOT, "README_AGENTS.md")).splitlines()
    out = set()
    for region in reference.regions(lines).values():
        out.update(range(region.start + 1, region.end + 1))
    return out


def _docstrings(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                out.add(id(body[0].value))
    return out


def _string_hits(path):
    tree = ast.parse(_read(path), path)
    docs = _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            docs.update(id(v) for v in node.values)
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}"
                           for v in node.values)
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and id(node) not in docs):
            text = node.value
        else:
            continue
        if " " in text.strip() and says_claude(text):
            yield rel(path), node.lineno, text


def hits():
    """Every hit, in a stable order."""
    out = []
    for name in ("skills/pm/SKILL.md", "README.md"):
        out.extend(_line_hits(os.path.join(ROOT, name)))
    out.extend(_line_hits(os.path.join(ROOT, "README_AGENTS.md"),
                          _generated_lines()))
    for path in _walk("reference", (".md",)):
        out.extend(_line_hits(path))
    for path in _walk("docs", (".md",), DOC_SKIP):
        out.extend(_line_hits(path))
    for path in _walk(os.path.join("pmtool", "static"), (".js", ".html")):
        out.extend(_line_hits(path))
    for path in _walk("pmtool", (".py",)):
        out.extend(_string_hits(path))
    return out


if __name__ == "__main__":
    for f, n, text in hits():
        print("%s:%d: %s" % (f, n, " ".join(text.split())[:300]))
