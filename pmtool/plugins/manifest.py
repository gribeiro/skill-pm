"""Load and validate ``pm-plugin.json`` (design section 4 and 10).

:func:`load` reads one plugin directory and returns a :class:`Manifest`, or
raises :class:`ManifestError` listing every problem found (bad schema, name
and directory mismatch, entry outside the directory, missing static files,
bad settings schema, ...). With ``compat=True`` (the default) it also checks
the pm version range and the plugin API version and raises
:class:`IncompatibleError` (a ``ManifestError`` carrying the parsed
manifest) when they don't fit.

It never imports plugin code. Also here: the tiny version grammar
(:func:`parse_version`, :func:`parse_range`, :func:`in_range`) and the
settings validator (:func:`check_setting`). Standard library only.
"""

import json
import math
import os
import re

from pmtool.plugins import API_VERSIONS, MANIFEST_VERSIONS

FILENAME = "pm-plugin.json"
MAX_MANIFEST_BYTES = 64 * 1024
MAX_DESCRIPTION = 200
PREF_KEY_MAX = 64  # prefs.KEY_RE

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
COMMAND_RE = re.compile(r"^[a-z][a-z0-9-]*$")
RUNNER_RE = re.compile(r"^[a-z0-9._-]{1,32}$")  # models._RUNNER_RE, non-empty
SETTING_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
KIND_GLOB_RE = re.compile(r"^[a-z0-9_*?\[\]!-]{1,64}$")
SEGMENT_RE = re.compile(r"^(?:[a-z0-9._-]+|\{[a-z_][a-z0-9_]*\})$")
VERSION_RE = re.compile(r"^\d+(?:\.\d+)*$")
CLAUSE_RE = re.compile(r"^(>=|<=|==|!=|>|<)\s*(\d+(?:\.\d+)*)$")

FIELDS = ("manifest", "name", "version", "description", "pm", "api",
          "entry", "requires", "replaces", "default_enabled", "provides",
          "settings")
PROVIDES = ("commands", "hooks", "routes", "static", "css",
            "model_runners", "test_runners", "keys", "pages")
# provides.keys: the board keys a plugin's modules use, "y" or "g y" (G
# then Y), checked against the board's own by pm plugin doctor
# (pmtool/plugins/keys.py).
BOARD_KEY_RE = re.compile(r"^(g )?[a-z0-9]$")
# provides.pages: the board pages a plugin's modules add with board.page()
# ("/hello"); the server serves index.html there (pmtool/plugins/pages.py).
PAGE_RE = re.compile(r"^/[a-z][a-z0-9-]{0,31}$")
# provides keys that are registered from Python (so need an entry).
PYTHON_PROVIDES = ("commands", "hooks", "routes", "model_runners",
                   "test_runners")
BEFORE_HOOKS = ("before_merge", "before_run_start")
ROUTE_METHODS = ("GET", "POST", "PUT")
SETTING_TYPES = ("string", "boolean", "integer", "number", "array", "object")
SETTING_FIELDS = ("type", "default", "enum", "minimum", "maximum",
                  "max_length", "description", "scope", "trusted", "set_with")
SETTING_SCOPES = ("global", "project", "both")
ORIGINS = ("builtin", "user", "project")


class ManifestError(ValueError):
    """A manifest that can't be used. ``errors`` lists every problem."""

    def __init__(self, path, errors, manifest=None):
        self.path = str(path)
        self.errors = list(errors)
        self.manifest = manifest
        super().__init__("%s: %s" % (self.path, "; ".join(self.errors)))


class IncompatibleError(ManifestError):
    """A valid manifest for another pm or plugin API version.
    ``manifest`` is the parsed :class:`Manifest`."""


# ---------------------------------------------------------------- versions

def parse_version(text):
    """``"1.2"`` -> ``(1, 2)``; ValueError for anything but dotted numbers."""
    if not isinstance(text, str) or not VERSION_RE.match(text.strip()):
        raise ValueError("invalid version %r: use dotted numbers like 1.2.0"
                         % (text,))
    return tuple(int(p) for p in text.strip().split("."))


def _cmp(a, b):
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return (a > b) - (a < b)


def parse_range(text):
    """``">=0.2.0,<0.4"`` -> ``[(">=", (0, 2, 0)), ("<", (0, 4))]``.
    ValueError on bad syntax. An empty string is not a range."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("invalid version range %r" % (text,))
    out = []
    for clause in text.split(","):
        m = CLAUSE_RE.match(clause.strip())
        if not m:
            raise ValueError("invalid version range %r: clause %r needs an "
                             "operator (>= > <= < == !=) and a dotted number"
                             % (text, clause.strip()))
        out.append((m.group(1), parse_version(m.group(2))))
    return out


_OPS = {">=": lambda c: c >= 0, ">": lambda c: c > 0,
        "<=": lambda c: c <= 0, "<": lambda c: c < 0,
        "==": lambda c: c == 0, "!=": lambda c: c != 0}


def in_range(version, spec):
    """True if ``version`` (string or tuple) satisfies range ``spec``
    (string or parsed). Missing version parts count as 0."""
    v = parse_version(version) if isinstance(version, str) else tuple(version)
    clauses = parse_range(spec) if isinstance(spec, str) else spec
    return all(_OPS[op](_cmp(v, bound)) for op, bound in clauses)


# ---------------------------------------------------------------- settings

def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v):
    return ((_is_int(v) or isinstance(v, float))
            and not (isinstance(v, float) and not math.isfinite(v)))


_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "integer": _is_int,
    "number": _is_number,
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
}


def check_setting(key, spec, value):
    """``value`` if it fits the setting schema ``spec``, else ValueError."""
    t = spec["type"]
    if not _TYPE_CHECKS[t](value):
        raise ValueError("setting %s must be of type %s, got %r"
                         % (key, t, value))
    if "enum" in spec and value not in spec["enum"]:
        raise ValueError("setting %s must be one of %s, got %r"
                         % (key, ", ".join(json.dumps(e) for e in spec["enum"]),
                            value))
    if "minimum" in spec and value < spec["minimum"]:
        raise ValueError("setting %s must be >= %s, got %r"
                         % (key, spec["minimum"], value))
    if "maximum" in spec and value > spec["maximum"]:
        raise ValueError("setting %s must be <= %s, got %r"
                         % (key, spec["maximum"], value))
    if "max_length" in spec and len(value) > spec["max_length"]:
        raise ValueError("setting %s is longer than %d characters"
                         % (key, spec["max_length"]))
    return value


def setting_pref_key(name, key, spec=None):
    """The pref a setting is stored in: ``plugins.<name>.<key>`` (the
    reserved prefix ``pm prefs`` and ``PUT /api/prefs`` refuse) for a
    trust-gated setting (``"trusted": true``: it decides what code runs,
    so only the plugin's own trust-checked command writes it, see
    ``pmtool.plugin_trust``), else ``plugin.<name>.<key>``."""
    if isinstance(spec, dict) and spec.get("trusted") is True:
        return "plugins.%s.%s" % (name, key)
    return legacy_pref_key(name, key)


def legacy_pref_key(name, key):
    """``plugin.<name>.<key>``: where every setting was stored before
    trust-gated settings moved under ``plugins.``."""
    return "plugin.%s.%s" % (name, key)


def setting_default(spec):
    """The declared default; ``""`` for a string setting without one."""
    if "default" in spec:
        return spec["default"]
    return ""


# ---------------------------------------------------------------- manifest

class Manifest:
    """A validated manifest. Attributes mirror the JSON fields (with
    ``provides`` filled in: every key present, lists), plus:

    ``root`` (absolute plugin directory), ``path`` (the JSON file),
    ``origin``, ``entry_path`` (absolute, or None), ``package_dir`` (the
    package directory when the entry is an ``__init__.py``, else None),
    ``warnings`` (unknown fields etc., for ``pm plugin doctor``) and
    ``raw`` (the parsed JSON).
    """

    def __init__(self, raw, root, origin):
        self.raw = raw
        self.root = root
        self.path = os.path.join(root, FILENAME)
        self.origin = origin
        self.manifest = raw["manifest"]
        self.name = raw["name"]
        self.version = raw["version"]
        self.description = raw["description"]
        self.pm = raw["pm"]
        self.api = raw["api"]
        self.entry = raw.get("entry")
        self.entry_path = None
        self.package_dir = None
        self.requires = dict(raw.get("requires") or {})
        self.replaces = list(raw.get("replaces") or [])
        self.default_enabled = bool(raw.get("default_enabled", False))
        prov = raw.get("provides") or {}
        self.provides = {k: list(prov.get(k) or []) for k in PROVIDES}
        self.settings = dict(raw.get("settings") or {})
        self.warnings = []

    @property
    def route_keys(self):
        """Declared routes as a set of ``(method, path)``."""
        return {(r["method"], r["path"]) for r in self.provides["routes"]}

    def summary(self):
        """One line: what the plugin provides (for ``pm plugin list``)."""
        parts = []
        for key in PROVIDES:
            items = self.provides[key]
            if not items:
                continue
            if key == "routes":
                items = ["%s %s" % (r["method"], r["path"] or "/")
                         for r in items]
            parts.append("%s: %s" % (key, ", ".join(items)))
        return "; ".join(parts) or "nothing"

    def to_dict(self):
        return {"name": self.name, "version": self.version,
                "description": self.description, "origin": self.origin,
                "root": self.root, "pm": self.pm, "api": self.api,
                "entry": self.entry, "requires": dict(self.requires),
                "replaces": list(self.replaces),
                "default_enabled": self.default_enabled,
                "provides": {k: list(v) for k, v in self.provides.items()},
                "settings": dict(self.settings),
                "warnings": list(self.warnings)}

    def __repr__(self):
        return "<Manifest %s %s (%s)>" % (self.name, self.version, self.origin)


def _inside(root, rel, errors, what):
    """Absolute path of ``rel`` under ``root`` if it stays inside (also
    after resolving symlinks), else None with an error appended."""
    if not isinstance(rel, str) or not rel.strip():
        errors.append("%s must be a non-empty relative path" % what)
        return None
    if os.path.isabs(rel) or "\\" in rel:
        errors.append("%s %r must be a relative path with / separators"
                      % (what, rel))
        return None
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        errors.append("%s %r must not contain empty, '.' or '..' segments"
                      % (what, rel))
        return None
    if any(p.startswith(".") for p in parts):
        errors.append("%s %r must not name a dotfile" % (what, rel))
        return None
    full = os.path.join(root, *parts)
    real_root = os.path.realpath(root)
    real = os.path.realpath(full)
    if real != real_root and not real.startswith(real_root + os.sep):
        errors.append("%s %r resolves outside the plugin directory"
                      % (what, rel))
        return None
    return full


def _check_list(prov, key, errors):
    items = prov.get(key, [])
    if not isinstance(items, list):
        errors.append("provides.%s must be a list" % key)
        return []
    return items


def _check_provides(prov, root, errors, warnings):
    if not isinstance(prov, dict):
        errors.append("provides must be an object")
        return
    for key in sorted(set(prov) - set(PROVIDES)):
        warnings.append("unknown provides key %r ignored" % key)
    for key in ("commands", "model_runners", "test_runners"):
        pat = COMMAND_RE if key == "commands" else RUNNER_RE
        items = _check_list(prov, key, errors)
        for it in items:
            if not isinstance(it, str) or not pat.match(it):
                errors.append("provides.%s: invalid name %r" % (key, it))
        if len(set(map(repr, items))) != len(items):
            errors.append("provides.%s has duplicates" % key)
    runners = prov.get("model_runners")
    if isinstance(runners, list) and "agent" in runners:
        errors.append("provides.model_runners: 'agent' is a built-in runner")
    hooks = _check_list(prov, "hooks", errors)
    for h in hooks:
        if not isinstance(h, str):
            errors.append("provides.hooks: invalid hook %r" % (h,))
        elif h.startswith("event:"):
            if not KIND_GLOB_RE.match(h[6:]):
                errors.append("provides.hooks: invalid event glob in %r" % h)
        elif h not in BEFORE_HOOKS:
            errors.append("provides.hooks: unknown hook %r (use event:<kind "
                          "glob>, before_merge or before_run_start)" % h)
    if len(set(map(repr, hooks))) != len(hooks):
        errors.append("provides.hooks has duplicates")
    seen = set()
    for r in _check_list(prov, "routes", errors):
        if not isinstance(r, dict) or set(r) - {"method", "path"}:
            errors.append("provides.routes: each route is {method, path}, "
                          "got %r" % (r,))
            continue
        method, path = r.get("method"), r.get("path")
        if method not in ROUTE_METHODS:
            errors.append("provides.routes: method must be one of %s, got %r"
                          % (", ".join(ROUTE_METHODS), method))
            continue
        try:
            path = normalize_route(path)
        except ValueError as e:
            errors.append("provides.routes: %s" % e)
            continue
        r["path"] = path
        if (method, path) in seen:
            errors.append("provides.routes: duplicate %s %s" % (method, path))
        seen.add((method, path))
    for key, exts in (("static", (".js", ".mjs")), ("css", (".css",))):
        items = _check_list(prov, key, errors)
        for it in items:
            full = _inside(os.path.join(root, "static"), it, errors,
                           "provides.%s entry" % key)
            if full is None:
                continue
            if not it.endswith(exts):
                errors.append("provides.%s: %r must end with %s"
                              % (key, it, " or ".join(exts)))
            elif not os.path.isfile(full):
                errors.append("provides.%s: static/%s does not exist"
                              % (key, it))
        if len(set(map(repr, items))) != len(items):
            errors.append("provides.%s has duplicates" % key)
    keys = _check_list(prov, "keys", errors)
    for k in keys:
        if not isinstance(k, str) or not BOARD_KEY_RE.match(k):
            errors.append("provides.keys: %r is not a lower-case letter or "
                          "digit, or \"g \" and one" % (k,))
    if len(set(map(repr, keys))) != len(keys):
        errors.append("provides.keys has duplicates")
    pages = _check_list(prov, "pages", errors)
    for pg in pages:
        if not isinstance(pg, str) or not PAGE_RE.match(pg):
            errors.append("provides.pages: %r is not a page path like "
                          "\"/hello\" (one lower-case segment)" % (pg,))
    if len(set(map(repr, pages))) != len(pages):
        errors.append("provides.pages has duplicates")


def normalize_route(path):
    """Route path without surrounding slashes; ValueError if a segment is
    neither a literal (``[a-z0-9._-]+``) nor a ``{name}`` placeholder.
    ``""`` is the plugin's root route."""
    if not isinstance(path, str):
        raise ValueError("route path must be a string, got %r" % (path,))
    p = path.strip("/")
    if p:
        names = []
        for seg in p.split("/"):
            if not SEGMENT_RE.match(seg) or seg.strip(".") == "":
                raise ValueError("invalid route path %r: segment %r"
                                 % (path, seg))
            if seg.startswith("{"):
                names.append(seg)
        if len(set(names)) != len(names):
            raise ValueError("invalid route path %r: repeated placeholder"
                             % path)
    return p


def _check_settings(name, settings, errors, warnings):
    if not isinstance(settings, dict):
        errors.append("settings must be an object")
        return
    for key, spec in settings.items():
        where = "settings.%s" % key
        if not SETTING_RE.match(key):
            errors.append("%s: key must be 1-32 characters of a-z, 0-9, _ "
                          "and -" % where)
            continue
        if not isinstance(spec, dict):
            errors.append("%s must be an object" % where)
            continue
        pk = setting_pref_key(name, key, spec)
        if isinstance(name, str) and len(pk) > PREF_KEY_MAX:
            errors.append("%s: %s is longer than %d characters"
                          % (where, pk, PREF_KEY_MAX))
        if "trusted" in spec and not isinstance(spec["trusted"], bool):
            errors.append("%s: trusted must be true or false" % where)
        if "set_with" in spec and not isinstance(spec["set_with"], str):
            errors.append("%s: set_with must be a string (the command that "
                          "changes it)" % where)
        for k in sorted(set(spec) - set(SETTING_FIELDS)):
            warnings.append("%s: unknown field %r ignored" % (where, k))
        t = spec.get("type")
        if t not in SETTING_TYPES:
            errors.append("%s: type must be one of %s"
                          % (where, ", ".join(SETTING_TYPES)))
            continue
        before = len(errors)
        if "scope" in spec and spec["scope"] not in SETTING_SCOPES:
            errors.append("%s: scope must be one of %s"
                          % (where, ", ".join(SETTING_SCOPES)))
        if "description" in spec and not isinstance(spec["description"], str):
            errors.append("%s: description must be a string" % where)
        if "enum" in spec and (not isinstance(spec["enum"], list)
                               or not spec["enum"]):
            errors.append("%s: enum must be a non-empty list" % where)
        for k in ("minimum", "maximum"):
            if k in spec:
                if t not in ("integer", "number"):
                    errors.append("%s: %s only applies to integer and number"
                                  % (where, k))
                elif not _is_number(spec[k]):
                    errors.append("%s: %s must be a number" % (where, k))
        if "max_length" in spec:
            if t not in ("string", "array"):
                errors.append("%s: max_length only applies to string and "
                              "array" % where)
            elif not _is_int(spec["max_length"]) or spec["max_length"] < 0:
                errors.append("%s: max_length must be a non-negative integer"
                              % where)
        if "default" not in spec and t != "string":
            errors.append("%s: a %s setting needs a default" % (where, t))
        if len(errors) == before and "default" in spec:
            try:
                check_setting(key, spec, spec["default"])
            except ValueError as e:
                errors.append("%s: default does not fit: %s" % (where, e))


def _validate(raw, root, dirname, errors, warnings):
    """Fill ``errors``/``warnings`` for the JSON object ``raw``."""
    for k in sorted(set(raw) - set(FIELDS)):
        warnings.append("unknown field %r ignored" % k)
    for k in ("manifest", "name", "version", "description", "pm", "api"):
        if k not in raw:
            errors.append("missing required field %r" % k)
    mv = raw.get("manifest")
    if "manifest" in raw and (not _is_int(mv) or mv not in MANIFEST_VERSIONS):
        errors.append("manifest version %r is not supported (supported: %s)"
                      % (mv, ", ".join(map(str, MANIFEST_VERSIONS))))
        return  # can't trust the rest under an unknown schema
    name = raw.get("name")
    if "name" in raw:
        if not isinstance(name, str) or not NAME_RE.match(name):
            errors.append("name %r must match %s (2-32 characters, lowercase, "
                          "starting with a letter)" % (name, NAME_RE.pattern))
        elif dirname is not None and name != dirname:
            errors.append("name %r must equal the directory name %r"
                          % (name, dirname))
    if "version" in raw:
        try:
            parse_version(raw["version"])
        except ValueError as e:
            errors.append(str(e))
    if "description" in raw:
        d = raw["description"]
        if not isinstance(d, str) or not d.strip():
            errors.append("description must be a non-empty string")
        elif len(d) > MAX_DESCRIPTION or "\n" in d:
            errors.append("description must be one line of at most %d "
                          "characters" % MAX_DESCRIPTION)
    if "pm" in raw:
        try:
            parse_range(raw["pm"])
        except ValueError as e:
            errors.append("pm: %s" % e)
    if "api" in raw and not _is_int(raw["api"]):
        errors.append("api must be an integer")
    if "entry" in raw:
        full = _inside(root, raw["entry"], errors, "entry")
        if full is not None:
            if not raw["entry"].endswith(".py"):
                errors.append("entry %r must be a .py file" % raw["entry"])
            elif not os.path.isfile(full):
                errors.append("entry %r does not exist" % raw["entry"])
    requires = raw.get("requires", {})
    if not isinstance(requires, dict):
        errors.append("requires must be an object {plugin: version range}")
    else:
        for dep, spec in requires.items():
            if not NAME_RE.match(dep):
                errors.append("requires: invalid plugin name %r" % dep)
            elif dep == name:
                errors.append("requires: a plugin can't require itself")
            try:
                parse_range(spec)
            except ValueError as e:
                errors.append("requires.%s: %s" % (dep, e))
    replaces = raw.get("replaces", [])
    if not isinstance(replaces, list):
        errors.append("replaces must be a list of plugin names")
    else:
        for r in replaces:
            if not isinstance(r, str) or not NAME_RE.match(r):
                errors.append("replaces: invalid plugin name %r" % (r,))
            elif r == name:
                errors.append("replaces: a plugin can't replace itself")
    if "default_enabled" in raw and not isinstance(raw["default_enabled"],
                                                   bool):
        errors.append("default_enabled must be true or false")
    prov = raw.get("provides", {})
    _check_provides(prov, root, errors, warnings)
    if isinstance(prov, dict) and "entry" not in raw:
        needs = [k for k in PYTHON_PROVIDES
                 if isinstance(prov.get(k), list) and prov.get(k)]
        if needs:
            errors.append("entry is required when provides declares %s"
                          % ", ".join(needs))
    _check_settings(name, raw.get("settings", {}), errors, warnings)


def load(path, origin="user", compat=True, pm_version=None):
    """Read and validate the plugin at ``path`` (its directory, or the
    ``pm-plugin.json`` inside it). Returns a :class:`Manifest`.

    Raises :class:`ManifestError` for an unusable manifest, and with
    ``compat`` :class:`IncompatibleError` when the pm version (default
    ``pmtool.__version__``) is outside ``pm`` or ``api`` isn't supported.
    The directory name must equal ``name``.
    """
    path = os.path.abspath(os.path.expanduser(str(path)))
    if os.path.basename(path) == FILENAME and not os.path.isdir(path):
        root = os.path.dirname(path)
    else:
        root = path
    file = os.path.join(root, FILENAME)
    if origin not in ORIGINS:
        raise ValueError("invalid origin %r" % (origin,))
    if not os.path.isfile(file):
        raise ManifestError(file, ["no %s found" % FILENAME])
    try:
        with open(file, "rb") as f:
            data = f.read(MAX_MANIFEST_BYTES + 1)
    except OSError as e:
        raise ManifestError(file, ["can't read: %s" % e])
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestError(file, ["larger than %d bytes" % MAX_MANIFEST_BYTES])
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ManifestError(file, ["not valid JSON: %s" % e])
    if not isinstance(raw, dict):
        raise ManifestError(file, ["must be a JSON object"])
    errors, warnings = [], []
    _validate(raw, root, os.path.basename(root), errors, warnings)
    if errors:
        raise ManifestError(file, errors)
    m = Manifest(raw, root, origin)
    m.warnings = warnings
    if m.entry:
        m.entry_path = os.path.join(root, *m.entry.split("/"))
        if os.path.basename(m.entry_path) == "__init__.py":
            m.package_dir = os.path.dirname(m.entry_path)
    if compat:
        problems = compat_problems(m, pm_version)
        if problems:
            raise IncompatibleError(file, problems, manifest=m)
    return m


def compat_problems(m, pm_version=None):
    """Why ``m`` can't run on this pm (pm range, API version); [] = fine."""
    if pm_version is None:
        import pmtool
        pm_version = pmtool.__version__
    out = []
    if not in_range(pm_version, m.pm):
        out.append("needs pm %s, this is pm %s" % (m.pm, pm_version))
    if m.api not in API_VERSIONS:
        out.append("written for plugin API %s, this pm supports %s"
                   % (m.api, ", ".join(map(str, API_VERSIONS))))
    return out
