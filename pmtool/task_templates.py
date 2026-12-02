"""Task templates: markdown skeletons a new task's detail starts from.

A template is a file ``<name>.md`` with a small front-matter block and a
markdown body::

    ---
    description: Something is broken: what happens, how to reproduce it.
    title_prefix: Spike:
    priority: P1
    owner: pm
    labels: bug, from-user
    ---
    ## What happens

    [[What you see now]]

    ## Done when

    - A test reproduces it and passes.

The front matter is strict ``key: value`` lines (no YAML): ``description``
is required; ``title_prefix``, ``priority`` (P0-P2), ``owner`` (pm, worker,
you), ``labels`` (comma-separated), ``size`` (S, M, L) and ``model`` (a
registered model name, checked when a task is made from it; see
:mod:`pmtool.routing`) are optional. The body is the detail
skeleton: ``[[...]]`` marks a blank to fill in, and it must have a done
definition (a "Done when" section).

Templates come from three places, by name, the later winning: the built-ins
in ``pmtool/templates/tasks/``, the user's in ``<pm home>/templates/tasks/``
and the repository's in ``.pm/templates/tasks/``. A file that doesn't parse
is skipped with a warning (``pm template list`` shows it); it never breaks
another command.

:func:`apply` is what ``pm task add --template`` and ``POST /api/tasks``
with ``template`` both use. :func:`lint` is ``pm task lint``. Standard
library only.
"""

import os
import re

from pmtool import db, paths  # text_mask: where it is used

BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "templates", "tasks")
SUBDIR = os.path.join("templates", "tasks")
PROJECT_SUBDIR = os.path.join(".pm", "templates", "tasks")
ORIGINS = ("built-in", "user", "project")
KEYS = ("description", "title_prefix", "priority", "owner", "labels",
        "size", "model")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
MAX_BYTES = 64 * 1024

# A blank: [[text]], the text starting with a non-space (so a shell test
# such as `[[ -f x ]]` in a brief is not one).
BLANK_RE = re.compile(r"\[\[(?! )[^\[\]\n]+\]\]")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
DONE_RE = re.compile(r"\b(done when|definition of done|done definition|"
                     r"acceptance criteria)\b", re.I)


class TemplateError(ValueError):
    """A template file that can't be used; the message names the file."""


# ---------------------------------------------------------------- parsing

def parse(text, name, origin="user", path=None):
    """The template in ``text`` as a dict; raises TemplateError."""
    from pmtool import text_mask
    where = path or name

    def fail(msg, line=None):
        raise TemplateError("%s%s: %s" % (
            where, ":%d" % line if line else "", msg))

    if not NAME_RE.match(name or ""):
        fail("the file name must be lowercase letters, digits and dashes "
             "(at most 48), then .md")
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        fail("must start with a '---' line, then key: value lines, then "
             "'---'", 1)
    fields, end = {}, None
    for i, line in enumerate(lines[1:], start=2):
        s = line.strip()
        if s == "---":
            end = i
            break
        if not s or s.startswith("#"):
            continue
        key, sep, value = s.partition(":")
        key = key.strip()
        if not sep:
            fail("expected 'key: value', got %r" % s, i)
        if key not in KEYS:
            fail("unknown key %r (allowed: %s)" % (key, ", ".join(KEYS)), i)
        if key in fields:
            fail("%r is given twice" % key, i)
        fields[key] = value.strip()
    if end is None:
        fail("the front matter has no closing '---' line")
    body = "\n".join(lines[end:]).strip("\n")
    if not fields.get("description"):
        fail("'description' is required (one line for pm template list)")
    for key, allowed in (("priority", db.PRIORITIES), ("owner", db.OWNERS)):
        if fields.get(key) and fields[key] not in allowed:
            fail("%s must be one of %s, got %r"
                 % (key, ", ".join(allowed), fields[key]))
    try:
        labels = db.clean_labels(fields.get("labels") or "")
    except ValueError as e:
        fail("labels: %s" % e)
    from pmtool import models, routing  # routing imports db
    try:
        size = routing.clean_size(fields.get("size") or None)
        model = fields.get("model") or None
        if model:
            models.check_name(model)
    except ValueError as e:
        fail(str(e))
    if not body.strip():
        fail("the body (the detail skeleton after the front matter) is "
             "empty")
    if not done_section(body)[0]:
        fail("the body needs a done definition: a '## Done when' section")
    # Template files are written outside pm (an agent can write one in the
    # repo): masked when read, like git data (pmtool/secret_columns.py).
    mask = text_mask.mask_text
    body = mask(body)
    return {"name": name, "origin": origin, "path": path,
            "description": mask(fields["description"]),
            "title_prefix": mask(fields.get("title_prefix", "")),
            "priority": fields.get("priority") or None,
            "owner": fields.get("owner") or None,
            "labels": labels, "size": size, "model": model,
            "body": body + "\n",
            "headings": headings(body)}


def load_file(path, origin):
    name = os.path.basename(path)[:-3]
    try:
        if os.path.getsize(path) > MAX_BYTES:
            raise TemplateError("%s: larger than %d KB"
                                % (path, MAX_BYTES // 1024))
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise TemplateError("%s: can't read it: %s" % (path, e)) from None
    return parse(text, name, origin, path)


# ---------------------------------------------------------------- finding

def user_dir():
    return os.path.join(paths.pm_home(), SUBDIR)


def project_dir(repo):
    """``<repo root>/.pm/templates/tasks``, or None outside a repository."""
    if not repo:
        return None
    from pmtool import gitops
    try:
        root = gitops.repo_root(repo)
    except Exception:  # noqa: BLE001 - not a repo, git missing: no project dir
        root = None
    return os.path.join(root, PROJECT_SUBDIR) if root else None


def dirs(repo=None):
    """[(origin, directory or None)] in precedence order, lowest first."""
    return [("built-in", BUILTIN_DIR), ("user", user_dir()),
            ("project", project_dir(repo))]


def load_all(repo=None):
    """``(templates, warnings)``: {name: template} sorted by name, the
    winning one per name (project over user over built-in), and one line
    per file that was skipped."""
    found, warnings = {}, []
    for origin, d in dirs(repo):
        if not d or not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            if not n.endswith(".md") or n.startswith("."):
                continue
            path = os.path.join(d, n)
            try:
                t = load_file(path, origin)
            except TemplateError as e:
                warnings.append("skipped %s" % e)
                continue
            if t["name"] in found:
                t["overrides"] = found[t["name"]]["origin"]
            found[t["name"]] = t
    return dict(sorted(found.items())), warnings


def get(name, repo=None):
    """The template called ``name``; KeyError (with what exists) if none."""
    templates, warnings = load_all(repo)
    if name in templates:
        return templates[name]
    broken = [w for w in warnings
              if os.path.basename(w.split(":")[0]).startswith(name + ".md")]
    hint = (" (%s)" % broken[0]) if broken else ""
    raise KeyError("no template %r%s; templates: %s"
                   % (name, hint, ", ".join(templates) or "none"))


# ---------------------------------------------------------------- sections

def headings(text):
    """The markdown headings' text, in order."""
    out, fence = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        m = None if fence else HEADING_RE.match(line)
        if m:
            out.append(m.group(2))
    return out


def blanks(text):
    """The unfilled ``[[...]]`` blanks in ``text``."""
    return BLANK_RE.findall(text or "")


def _norm(h):
    return " ".join(h.lower().split())


def done_section(text):
    """``(found, content)``: whether ``text`` has a done definition, and its
    text. A heading such as "## Done when" (its content runs to the next
    heading), or a sentence with "Done when ..." (the rest of its line, or
    the lines after it when the line ends there)."""
    lines = (text or "").split("\n")
    for i, line in enumerate(lines):  # a heading first
        h = HEADING_RE.match(line)
        if h and DONE_RE.search(h.group(2)):
            rest = []
            for nxt in lines[i + 1:]:
                if HEADING_RE.match(nxt):
                    break
                rest.append(nxt)
            return True, "\n".join(rest).strip()
    for i, line in enumerate(lines):
        m = DONE_RE.search(line)
        if not m:
            continue
        tail = line[m.end():].strip(" \t:*_-")
        if tail:
            return True, tail
        rest = []
        for nxt in lines[i + 1:]:
            if HEADING_RE.match(nxt) or (rest and not nxt.strip()):
                break
            if nxt.strip():
                rest.append(nxt)
        return True, "\n".join(rest).strip()
    return False, ""


def fill_first_blank(body, text):
    """``body`` with ``text`` in place of its first blank section: the
    content of the first heading's section that has a ``[[...]]`` blank
    (the heading stays). With no such section, the first blank itself is
    replaced; with no blank at all, ``text`` goes before the body."""
    text = text.strip()
    if not text:
        return body
    lines = body.split("\n")
    starts = [i for i, ln in enumerate(lines) if HEADING_RE.match(ln)]
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        section = "\n".join(lines[start + 1:end])
        if BLANK_RE.search(section):
            tail = [""] if end < len(lines) else []
            out = lines[:start + 1] + ["", text] + tail + lines[end:]
            return "\n".join(out).rstrip("\n") + "\n"
    if BLANK_RE.search(body):
        return BLANK_RE.sub(lambda m: text, body, count=1)
    return text + "\n\n" + body


def from_template(tpl, detail):
    """Whether ``detail`` is used as it is: it was written from ``tpl``'s
    skeleton (it still has one of its headings or a blank), or it is a
    whole brief of its own (it has a done definition with content)."""
    if blanks(detail):
        return True
    found, content = done_section(detail)
    if found and content.strip(" \t\n-*.:"):
        return True
    mine = {_norm(h) for h in tpl["headings"]}
    return any(_norm(h) in mine for h in headings(detail))


# ---------------------------------------------------------------- applying

def apply(tpl, title, detail="", priority=None, owner=None, labels=()):
    """A new task's fields from ``tpl`` and what was given:

    * title: the template's ``title_prefix`` goes first, unless the title
      already starts with it;
    * detail: empty -> the skeleton; text that was written from the
      skeleton (it has one of its headings or a blank) or that has its own
      done definition -> as it is; other text -> put in the skeleton's
      first blank section, the rest of the skeleton kept for the PM or the
      worker to fill in;
    * priority, owner: the given value, else the template's, else P1 / pm;
    * labels: the template's plus the given ones;
    * size, model: the template's (the caller's flags win).
    """
    title = " ".join((title or "").split())
    prefix = tpl.get("title_prefix") or ""
    if prefix and not title.lower().startswith(prefix.lower()):
        title = prefix + " " + title
    detail = (detail or "").strip()
    if not detail:
        detail = tpl["body"].strip()
    elif not from_template(tpl, detail):
        detail = fill_first_blank(tpl["body"], detail).strip()
    return {"title": title, "detail": detail,
            "priority": priority or tpl.get("priority") or "P1",
            "owner": owner or tpl.get("owner") or "pm",
            "labels": db.clean_labels(list(tpl.get("labels") or [])
                                      + list(labels or [])),
            "size": tpl.get("size"), "model": tpl.get("model")}


# ---------------------------------------------------------------- lint

def lint(detail, parent_detail=None):
    """What keeps ``detail`` from being a usable brief, as sentences
    (empty: none). A sub-task with no done definition of its own uses its
    parent's (``parent_detail``) when that has one."""
    problems = []
    found, content = done_section(detail)
    if not found and parent_detail:
        p_found, p_content = done_section(parent_detail)
        if p_found and p_content.strip(" \t\n-*.:"):
            found, content = True, p_content
    if not found:
        problems.append('no done definition: add a "Done when" section '
                        "with a check someone can run or see")
    elif not content or not content.strip(" \t\n-*.:"):
        problems.append('the "Done when" section is empty')
    left = blanks(detail)
    if left:
        def short(b):
            return b if len(b) <= 44 else b[:40].rstrip() + "…]]"
        shown = ", ".join(short(b) for b in left[:2]) + (
            " and %d more" % (len(left) - 2) if len(left) > 2 else "")
        problems.append("%d unfilled template blank%s: %s"
                        % (len(left), "" if len(left) == 1 else "s", shown))
    return problems


def summary(t, body=False):
    """A template as the CLI's and API's JSON show it."""
    out = {k: t[k] for k in ("name", "origin", "description",
                             "title_prefix", "priority", "owner", "labels",
                             "path")}
    if t.get("overrides"):
        out["overrides"] = t["overrides"]
    if body:
        out["body"] = t["body"]
        out["headings"] = t["headings"]
        out["blanks"] = blanks(t["body"])
    return out
