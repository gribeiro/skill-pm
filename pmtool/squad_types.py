"""Squad types: what kind of work a squad does, as one Markdown file each
(docs/spikes/squad-types.md, section 3; docs/squad-types.md).

A type file ``<name>.md`` is strict ``key: value`` front matter between two
``---`` lines, then exactly three sections, in this order::

    ---
    description: Writes a document people will read.
    delivers: document
    review: checklist, agent, user
    scope: docs/**
    template: feature
    ---
    ## Lead

    What the squad's lead does differently from the generic squad lead.

    ## Worker

    What the lead puts in every worker's brief.

    ## Done when

    - A checklist the lead answers yes or no, with evidence.

Keys: ``description`` (one line, required), ``delivers`` (``branch``,
``document`` or ``decision``, required), ``review`` (one or more of
``tests``, ``checklist``, ``agent``, ``user``, comma-separated, required),
``check`` (a command, optional: stored and shown, never run here),
``needs`` (tools the work asks for: ``web``; optional), ``scope`` (default
path globs, comma-separated; optional) and ``template`` (a task template
name; optional, and it must exist).

A type is instructions an agent will follow, so nothing is guessed: an
unknown or repeated key, an empty or bad value, a missing, repeated,
misplaced or empty section, a Done when that is not a checklist, a heading
or text outside the three sections, a code fence never closed, an invisible
or control character, a file over :data:`MAX_BYTES` or a file name that is
not a plain slug each refuse the whole file with one sentence that names
the file and, where there is one, the line (:class:`SquadTypeError`).

Types come from three places, the later winning by name, as task templates
do (:mod:`pmtool.task_templates`): the built-ins in
``pmtool/templates/squads/``, the user's in ``<pm home>/templates/squads/``
and the repository's in ``.pm/templates/squads/``. Unlike a broken task
template, a broken type file is not skipped in favour of the one it would
override: its name is broken (``pm squad type list`` says why) until the
file is fixed or removed, so a type the user meant to change never falls
back to another text unseen.

Each loaded type carries where it came from (``origin``, ``built_in``) and
``digest``, ``"sha256:<hex>"`` over the file's exact bytes: what the user's
acceptance of a non-built-in type will record (the follow-up task
``squad-type-grants``). The text shown and handed on is masked like a task
template's (it is written outside pm); the digest is of the file as it is.
Loading never runs anything a type names. Standard library only."""

import hashlib
import os
import re
import unicodedata

BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "templates", "squads")
SUBDIR = os.path.join("templates", "squads")
PROJECT_SUBDIR = os.path.join(".pm", "templates", "squads")
ORIGINS = ("built-in", "user", "project")
BUILTINS = ("build", "qa", "design", "research", "writing")

KEYS = ("description", "delivers", "review", "check", "needs", "scope",
        "template")
REQUIRED = ("description", "delivers", "review")
DELIVERS = ("branch", "document", "decision")
REVIEWS = ("tests", "checklist", "agent", "user")
NEEDS = ("web",)
SECTIONS = ("Lead", "Worker", "Done when")

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
MAX_BYTES = 32 * 1024
MAX_DESCRIPTION = 200
MAX_CHECK = 300
# A scope glob: repo-relative, no spaces or commas, glob characters allowed.
GLOB_RE = re.compile(r"^[A-Za-z0-9._/*?\[\]!@+-]{1,200}$")
# A key that may be echoed in a refusal (anything else is "a key").
_SAFE_KEY = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_HEADING = re.compile(r"^(#{1,6})(?:\s+(.*?))?\s*$")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


class SquadTypeError(ValueError):
    """A type file pm won't use. ``str()`` is one sentence naming the file
    (and the line, when there is one); ``path``, ``line`` and ``reason``
    hold the parts."""

    def __init__(self, path, reason, line=None):
        self.path, self.reason, self.line = path, reason, line
        where = "%s, line %d" % (path, line) if line else path
        super().__init__("%s: %s." % (where, reason))


# ---------------------------------------------------------------- parsing

def digest(data):
    """``"sha256:<hex>"`` of ``data`` (bytes): a type file's exact bytes."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _bad_char(line):
    """The first control, format (bidi, zero-width) or private-use
    character in ``line`` (a tab is fine), or None."""
    for ch in line:
        if ch == "\t":
            continue
        if unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs", "Cn"):
            return ch
    return None


def _list(value):
    return [v.strip() for v in value.split(",")]


def _shown_path(path):
    """``path`` for a refusal: its folder as it is (pm's, the user's or the
    repository's), its file name quoted for an agent reader when it isn't a
    plain ``<slug>.md`` (someone else chose it)."""
    if not path:
        return "(no file)"
    d, base = os.path.split(path)
    if NAME_RE.match(base[:-3] if base.endswith(".md") else "") and \
            base.endswith(".md"):
        return path
    from pmtool import ref_fence
    return os.path.join(d, ref_fence.quote(base, 120))


def parse(data, name, origin="user", path=None, templates=None):
    """The type in ``data`` (the file's bytes) as a dict; raises
    :class:`SquadTypeError`. ``templates``: the task template names that
    exist (``template:`` must be one), or None not to check."""
    where = path or (name + ".md")

    def fail(reason, line=None):
        raise SquadTypeError(_shown_path(where), reason, line)

    if not NAME_RE.match(name or ""):
        fail("the file name must be a plain slug: lowercase letters, digits "
             "and dashes, at most 48, starting with a letter or digit, then "
             ".md")
    if len(data) > MAX_BYTES:
        fail("the file is %d bytes, over the limit of %d KB for a type"
             % (len(data), MAX_BYTES // 1024))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        fail("the file is not UTF-8 text")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for i, line in enumerate(lines, start=1):
        if line.endswith("\r"):  # a CRLF file: the \r ends the line
            line = lines[i - 1] = line[:-1]
        ch = _bad_char(line)
        if ch is not None:
            fail("it has an invisible or control character (U+%04X), which "
                 "could hide text from the person who reads the file"
                 % ord(ch), i)

    # ---- front matter
    if not lines or lines[0] != "---":
        fail("a type file starts with a line '---', then its key: value "
             "lines, then a line '---'", 1)
    fields, at, end = {}, {}, None
    for i in range(1, len(lines)):
        n, s = i + 1, lines[i]
        if s == "---":
            end = i
            break
        if not s.strip():
            continue
        key, sep, value = s.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not key:
            fail("expected a 'key: value' line", n)
        if key not in KEYS:
            shown = " '%s'" % key if _SAFE_KEY.match(key) else ""
            fail("unknown key%s; a type's keys are %s"
                 % (shown, ", ".join(KEYS)), n)
        if key in fields:
            fail("'%s' is given twice" % key, n)
        if not value:
            fail("'%s' has no value; leave the line out if the type has "
                 "none" % key, n)
        fields[key], at[key] = value, n
    if end is None:
        fail("the front matter has no closing '---' line", len(lines) or 1)
    for key in REQUIRED:
        if key not in fields:
            fail("'%s' is required in the front matter" % key, end + 1)

    if len(fields["description"]) > MAX_DESCRIPTION:
        fail("'description' is one line of at most %d characters"
             % MAX_DESCRIPTION, at["description"])
    if fields["delivers"] not in DELIVERS:
        fail("'delivers' must be one of %s" % ", ".join(DELIVERS),
             at["delivers"])
    review = _list(fields["review"])
    if any(r not in REVIEWS for r in review):
        fail("'review' is one or more of %s, separated by commas"
             % ", ".join(REVIEWS), at["review"])
    if len(set(review)) != len(review):
        fail("'review' names the same kind twice", at["review"])
    needs = []
    if "needs" in fields:
        needs = _list(fields["needs"])
        if any(x not in NEEDS for x in needs):
            fail("'needs' is one or more of %s, separated by commas"
                 % ", ".join(NEEDS), at["needs"])
        if len(set(needs)) != len(needs):
            fail("'needs' names the same tool twice", at["needs"])
    scope = []
    if "scope" in fields:
        scope = _list(fields["scope"])
        for g in scope:
            if not GLOB_RE.match(g) or g.startswith("/") or \
                    ".." in g.split("/"):
                fail("'scope' is repository-relative path globs separated "
                     "by commas, with no spaces, no leading '/' and no '..'",
                     at["scope"])
        if len(set(scope)) != len(scope):
            fail("'scope' names the same glob twice", at["scope"])
    if len(fields.get("check", "")) > MAX_CHECK:
        fail("'check' is one command of at most %d characters" % MAX_CHECK,
             at["check"])
    template = fields.get("template")
    if template is not None:
        if not NAME_RE.match(template):
            fail("'template' is a task template's name (pm template list)",
                 at["template"])
        if templates is not None and template not in templates:
            fail("'template' names task template '%s', which doesn't exist "
                 "here (pm template list)" % template, at["template"])

    # ---- sections
    found, cur, fence = {}, None, None
    for i in range(end + 1, len(lines)):
        n, s = i + 1, lines[i]
        f = _FENCE.match(s)
        if fence is not None:
            if f and f.group(1)[0] == fence[0] and \
                    len(f.group(1)) >= len(fence) and \
                    not s.strip()[len(f.group(1)):].strip():
                fence = None
            found[cur]["lines"].append(s)
            continue
        h = _HEADING.match(s)
        if h:
            level, title = len(h.group(1)), (h.group(2) or "").strip()
            if level == 2:
                expected = SECTIONS[len(found)] if len(found) < 3 else None
                if title in found:
                    fail("the section '## %s' is given twice" % title, n)
                if title not in SECTIONS:
                    fail("a type has exactly three sections, '## Lead', "
                         "'## Worker' and '## Done when', and this heading "
                         "is not one of them", n)
                if title != expected:
                    fail("the section '## %s' is missing before this line "
                         "(the sections are '## Lead', '## Worker' and "
                         "'## Done when', in that order)" % expected, n)
                cur = title
                found[cur] = {"line": n, "lines": []}
                continue
            if level == 1:
                fail("a '# ' heading is not allowed; inside a section use "
                     "'### ' or smaller", n)
        if cur is None:
            if s.strip():
                fail("text before '## Lead'; everything after the front "
                     "matter belongs to a section", n)
            continue
        if f:
            fence = f.group(1)
        found[cur]["lines"].append(s)
    last = len(lines)
    if fence is not None:
        fail("a code fence is never closed", last)
    for title in SECTIONS:
        if title not in found:
            fail("the section '## %s' is missing" % title, last)
    out = {}
    for title in SECTIONS:
        body = "\n".join(found[title]["lines"]).strip("\n")
        if not body.strip():
            fail("the section '## %s' is empty" % title,
                 found[title]["line"])
        out[title] = body

    # ---- Done when: a checklist
    items = []
    start = found["Done when"]["line"]
    for k, s in enumerate(found["Done when"]["lines"]):
        n = start + 1 + k
        if not s.strip():
            continue
        if s.startswith("- "):
            item = s[2:].strip()
            if item.startswith("[ ]") or item.startswith("[x]"):
                item = item[3:].strip()
            if not item:
                fail("an empty item in '## Done when'", n)
            items.append(item)
        elif s.startswith("  ") and items:
            items[-1] += " " + s.strip()
        else:
            fail("'## Done when' is a checklist: each item a line starting "
                 "with '- ', its continuation lines indented", n)

    # The file is written outside pm (an agent can write one in the
    # repository): its text is masked when read, like a task template's.
    from pmtool import text_mask
    mask = text_mask.mask_text
    whole = "\n".join(lines) + "\n"
    shown = mask(whole)
    return {
        "name": name, "origin": origin, "built_in": origin == "built-in",
        "path": path, "digest": digest(data), "bytes": len(data),
        "description": mask(fields["description"]),
        "delivers": fields["delivers"], "review": review,
        "check": mask(fields["check"]) if "check" in fields else None,
        "needs": needs, "scope": scope, "template": template,
        "lead": mask(out["Lead"]), "worker": mask(out["Worker"]),
        "done_when": mask(out["Done when"]),
        "done_items": [mask(x) for x in items],
        "text": shown, "masked": shown != whole,
    }


def load_file(path, origin, templates=None):
    """The type in the file at ``path``; :class:`SquadTypeError` if pm
    won't use it."""
    base = os.path.basename(path)
    name = base[:-3] if base.endswith(".md") else base
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            raise SquadTypeError(_shown_path(path), "the file is %d bytes, "
                                 "over the limit of %d KB for a type"
                                 % (size, MAX_BYTES // 1024))
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise SquadTypeError(_shown_path(path), "pm can't read it (%s)"
                             % (e.strerror or "error")) from None
    return parse(data, name, origin, path, templates)


# ---------------------------------------------------------------- finding

def user_dir():
    from pmtool import paths
    return os.path.join(paths.pm_home(), SUBDIR)


def project_dir(repo):
    """``<repo root>/.pm/templates/squads``, or None outside a
    repository."""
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


def _template_names(repo):
    from pmtool import task_templates
    return set(task_templates.load_all(repo)[0])


def load_all(repo=None):
    """``(types, broken)``, both {name: ...} sorted by name. ``types``: the
    winning type per name (project over user over built-in), with
    ``overrides`` naming the origin it hides. ``broken``: the names whose
    winning file pm won't use, {name, origin, path, error}; such a name is
    not in ``types`` (it never falls back to the file it would hide)."""
    templates = _template_names(repo)
    winners = {}
    for origin, d in dirs(repo):
        if not d or not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            if not n.endswith(".md") or n.startswith("."):
                continue
            path = os.path.join(d, n)
            name = n[:-3]
            try:
                entry = load_file(path, origin, templates)
            except SquadTypeError as e:
                entry = {"name": name, "origin": origin,
                         "built_in": origin == "built-in", "path": path,
                         "error": str(e), "line": e.line,
                         "reason": e.reason, "where": e.path,
                         "broken": True}
            if name in winners:
                entry["overrides"] = winners[name]["origin"]
            winners[name] = entry
    types = {k: v for k, v in sorted(winners.items()) if not v.get("broken")}
    broken = {k: v for k, v in sorted(winners.items()) if v.get("broken")}
    return types, broken


def get(name, repo=None):
    """The type called ``name``: SquadTypeError when its file is broken,
    KeyError when there is none."""
    types, broken = load_all(repo)
    if name in types:
        return types[name]
    if name in broken:
        b = broken[name]
        raise SquadTypeError(b["where"], b["reason"], b["line"])
    raise KeyError("no squad type %s; types: %s"
                   % (_named(name), ", ".join(types) or "none"))


def _named(name):
    from pmtool import ref_fence
    return ref_fence.named(name)


def summary(t, text=False):
    """A type as ``--json`` shows it; ``text``: with its sections and the
    whole file."""
    keys = ("name", "origin", "built_in", "path", "digest", "description",
            "delivers", "review", "check", "needs", "scope", "template")
    out = {k: t[k] for k in keys}
    if t.get("overrides"):
        out["overrides"] = t["overrides"]
    if text:
        out.update({"lead": t["lead"], "worker": t["worker"],
                    "done_when": t["done_when"],
                    "done_items": t["done_items"], "text": t["text"],
                    "masked": t["masked"], "bytes": t["bytes"]})
    return out
