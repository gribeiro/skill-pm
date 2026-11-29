"""Board themes: one stylesheet per theme in ``pmtool/static/themes/``.

A theme is ``static/themes/<id>.css``: a manifest comment, then one
``:root[data-theme-name="<id>"] { ... }`` block that sets design tokens,
and optionally ``@font-face`` rules for fonts bundled under
``static/themes/fonts/``. Nothing lists the themes: the page links every
file (``board_assets.theme_stylesheets``), ``GET /api/themes`` lists them
(``routes/themes.py``), and ``scripts/contrast_check.py`` and
``tests/test_themes.py`` check each one. The default theme is app.css
itself (no attribute on ``<html>``). The contract for theme authors is
``docs/design/themes.md``; this module is its executable half.

Standard library only.
"""

import json
import os
import re

from pmtool import board_assets

STATIC_DIR = board_assets.STATIC_DIR
DIR = "themes"
FONTS = "fonts"
DEFAULT_ID = "default"
ATTRIBUTE = "data-theme-name"
ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")

DEFAULT_MANIFEST = {
    "id": DEFAULT_ID,
    "name": "ServicePM",
    "author": "ServicePM",
    "licence": "ServicePM (original)",
    "credit": "",
    "description": "The board's own look: sage neutrals, a forest-green "
                   "accent, system fonts.",
}
MANIFEST_REQUIRED = ("id", "name", "author", "licence", "description")
MANIFEST_OPTIONAL = ("credit",)

# Colour tokens every theme sets, each a light-dark(#rrggbb, #rrggbb) pair:
# the app.css palette and the two badge fills of css/002-chips.css. Every
# other colour on the page is one of these or a role aliasing one.
REQUIRED = (
    "bg", "lane", "lane-drop", "card", "fg", "muted", "line", "border",
    "accent", "accent-fg", "accent-soft", "focus",
    "p0", "p1", "p2", "blocked", "you", "you-soft", "error", "error-soft",
    "live", "warn", "progress-soft", "amber-soft",
)

# Tokens a theme may set, with what a value may be. Anything else (roles,
# spacing, control heights, z-index, motion, the focus ring) is fixed: the
# layout and accessibility tests pin it.
FONT_TOKENS = ("font-body", "font-mono", "font-heading", "font-figures")
SHADOW_TOKENS = ("shadow-1", "shadow-2", "shadow-3", "shadow-4",
                 "sheet-shadow")
FREE_COLOUR_TOKENS = ("selection", "backdrop", "surface-hover")
# name: (min px, max px)
RADIUS_TOKENS = {
    "radius-xs": (0, 4), "radius-sm": (0, 8), "radius-md": (0, 12),
    "radius-lg": (0, 16), "radius-xl": (0, 24), "radius-pill": (0, 999),
}
SIZE_TOKENS = {
    "text-3xs": (10, 11), "text-2xs": (11, 12), "text-xs": (12, 13),
    "text-sm": (12, 14), "text-md": (13, 15), "text-lg": (16, 17),
    "text-xl": (17, 19), "text-2xl": (19, 22),
}
# name: (min, max, unit)
NUMBER_TOKENS = {
    "leading": (1.3, 1.6, ""), "leading-tight": (1.15, 1.35, ""),
    "tracking-tight": (-0.02, 0.0, "em"), "tracking-caps": (0.0, 0.1, "em"),
    "label-tracking": (0.0, 0.1, "em"),
    "weight-regular": (300, 500, ""), "weight-medium": (400, 600, ""),
    "weight-semibold": (500, 700, ""), "weight-bold": (600, 800, ""),
}
# name: the values it may take. --label-caps is never uppercase: Chrome
# spells an upper-cased label out as its accessible name (pass-2.md).
CHOICE_TOKENS = {"label-caps": ("normal", "all-small-caps")}
OPTIONAL = (FONT_TOKENS + SHADOW_TOKENS + FREE_COLOUR_TOKENS
            + tuple(RADIUS_TOKENS) + tuple(SIZE_TOKENS) + tuple(NUMBER_TOKENS)
            + tuple(CHOICE_TOKENS))
ALLOWED = REQUIRED + OPTIONAL

GENERIC_FAMILIES = ("serif", "sans-serif", "monospace", "cursive", "fantasy",
                    "system-ui", "ui-serif", "ui-sans-serif", "ui-monospace",
                    "ui-rounded", "math", "emoji")
FONT_FILE_MAX = 100 * 1024     # bytes per .woff2 file
THEME_FONTS_MAX = 250 * 1024   # bytes of fonts per theme
LICENCE_NAMES = ("LICENSE.txt", "OFL.txt", "LICENSE.md")

HEX6 = r"#[0-9a-f]{6}"
PAIR_RE = re.compile(r"^light-dark\(\s*(%s)\s*,\s*(%s)\s*\)$" % (HEX6, HEX6))
MANIFEST_RE = re.compile(r"\A\s*/\*\s*theme\s*\n(.*?)\*/", re.S)
FIELD_RE = re.compile(r"^\s*([a-z]+)\s*:\s*(.*?)\s*$")
DECL_RE = re.compile(r"--([\w-]+)\s*:\s*([^;]*);")
FONT_SRC_RE = re.compile(r'url\("(/themes/fonts/([\w.-]+))"\)\s*format\("woff2"\)')


def themes_dir(static=STATIC_DIR):
    return os.path.join(static, DIR)


def theme_ids(static=STATIC_DIR):
    """The id of every theme file, sorted (the file name without .css)."""
    d = themes_dir(static)
    if not os.path.isdir(d):
        return []
    return sorted(n[:-4] for n in os.listdir(d)
                  if n.endswith(".css") and not n.startswith("."))


def read(theme_id, static=STATIC_DIR):
    with open(os.path.join(themes_dir(static), theme_id + ".css"),
              encoding="utf-8") as f:
        return f.read()


def _strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def manifest(css):
    """{field: value} from the ``/* theme`` comment at the top, or {}."""
    m = MANIFEST_RE.match(css)
    if not m:
        return {}
    out = {}
    base = None   # the fields' indent: the first line's
    for line in m.group(1).splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if base is None:
            base = indent
        # A line indented past the fields continues the previous value,
        # even when it reads like a field ("https://...", "note: ...").
        f = None if (out and indent > base) else FIELD_RE.match(line)
        if f:
            out[f.group(1)] = f.group(2)
        elif out:
            # A continuation line of the previous field.
            last = list(out)[-1]
            out[last] = (out[last] + " " + line.strip()).strip()
    return out


def blocks(css):
    """[(prelude, body)] of the top-level blocks, comments removed."""
    css = _strip_comments(css)
    out, i = [], 0
    while True:
        j = css.find("{", i)
        if j < 0:
            if css[i:].strip():
                out.append((css[i:].strip(), None))
            return out
        k = css.find("}", j)
        if k < 0:
            out.append((css[i:j].strip(), None))
            return out
        out.append((css[i:j].strip(), css[j + 1:k]))
        i = k + 1


def declarations(body):
    """{token: value} of the custom properties in a block body."""
    return {n: " ".join(v.split()) for n, v in DECL_RE.findall(body or "")}


def selector(theme_id):
    return ':root[%s="%s"]' % (ATTRIBUTE, theme_id)


def tokens(css, theme_id):
    """The tokens the theme's ``:root[data-theme-name]`` block sets."""
    for prelude, body in blocks(css):
        if prelude == selector(theme_id):
            return declarations(body)
    return {}


def colours(toks):
    """{"light": {token: hex}, "dark": {...}} of its light-dark() pairs."""
    lt, dk = {}, {}
    for name, value in toks.items():
        m = PAIR_RE.match(value.lower())
        if m:
            lt[name], dk[name] = m.group(1), m.group(2)
    return {"light": lt, "dark": dk}


def _px(value):
    m = re.match(r"^(\d+(?:\.\d+)?)px$", value)
    return float(m.group(1)) if m else (0.0 if value == "0" else None)


def _families(value):
    return [f.strip() for f in value.split(",") if f.strip()]


def font_faces(css):
    """[(family, [font file names])] of the @font-face rules."""
    out = []
    for prelude, body in blocks(css):
        if prelude == "@font-face":
            fam = re.search(r"font-family\s*:\s*([^;]+);", body or "")
            out.append(((fam.group(1).strip().strip('"\'') if fam else ""),
                        [m.group(2) for m in FONT_SRC_RE.finditer(body or "")]))
    return out


def problems(theme_id, css=None, static=STATIC_DIR):
    """Everything wrong with a theme file, as sentences naming the theme;
    [] when it keeps the contract (docs/design/themes.md)."""
    where = "themes/%s.css" % theme_id
    if css is None:
        css = read(theme_id, static)
    out = []
    if not ID_RE.match(theme_id) or theme_id == DEFAULT_ID:
        out.append("%s: the id must be 2-32 of a-z, 0-9 and -, start with a "
                   "letter, and not be %r" % (where, DEFAULT_ID))
    man = manifest(css)
    if not man:
        out.append("%s: no manifest: start the file with a /* theme ... */ "
                   "comment" % where)
    for f in MANIFEST_REQUIRED:
        if man and not man.get(f):
            out.append("%s: manifest field %r is missing" % (where, f))
    for f in man:
        if f not in MANIFEST_REQUIRED + MANIFEST_OPTIONAL:
            out.append("%s: unknown manifest field %r" % (where, f))
    if man.get("id") and man["id"] != theme_id:
        out.append("%s: manifest id %r is not the file name" % (where, man["id"]))
    if "!important" in css or "@import" in css:
        out.append("%s: no !important or @import" % where)
    sel = selector(theme_id)
    found = 0
    for prelude, body in blocks(css):
        if body is None:
            out.append("%s: stray text or an unclosed block: %r"
                       % (where, prelude[:40]))
        elif prelude == sel:
            found += 1
        elif prelude != "@font-face":
            out.append("%s: only %s { ... } and @font-face blocks are allowed, "
                       "not %r" % (where, sel, prelude[:60]))
    if found != 1:
        out.append("%s: needs exactly one %s { ... } block (found %d)"
                   % (where, sel, found))
    toks = tokens(css, theme_id)
    for name in REQUIRED:
        if name not in toks:
            out.append("%s: required token --%s is missing" % (where, name))
    for name, value in toks.items():
        out += _token_problems(where, name, value)
    out += _font_problems(where, theme_id, css, static)
    return out


def _token_problems(where, name, value):
    bad = lambda why: ["%s: --%s: %s (got %r)" % (where, name, why, value)]
    low = value.lower()
    if name not in ALLOWED:
        return ["%s: --%s is not a token a theme may set (see "
                "docs/design/themes.md, Tokens)" % (where, name)]
    if "url(" in low or ("var(--" in low and name in REQUIRED):
        return bad("no url() or var() here")
    if name in REQUIRED:
        return [] if PAIR_RE.match(low) else bad(
            "must be light-dark(#rrggbb, #rrggbb)")
    if name in RADIUS_TOKENS:
        lo, hi = RADIUS_TOKENS[name]
        v = _px(value)
        return [] if v is not None and lo <= v <= hi else bad(
            "must be 0 or %g-%gpx" % (lo, hi))
    if name in SIZE_TOKENS:
        lo, hi = SIZE_TOKENS[name]
        v = _px(value)
        return [] if v is not None and lo <= v <= hi else bad(
            "must be %g-%gpx" % (lo, hi))
    if name in NUMBER_TOKENS:
        lo, hi, unit = NUMBER_TOKENS[name]
        m = re.match(r"^(-?\d*\.?\d+)%s$" % unit, value)
        if not m and value == "0":
            m = re.match(r"^(0)$", value)
        return [] if m and lo <= float(m.group(1)) <= hi else bad(
            "must be %g-%g%s" % (lo, hi, unit))
    if name in CHOICE_TOKENS:
        ok = CHOICE_TOKENS[name]
        return [] if low in ok else bad("must be one of: %s" % ", ".join(ok))
    if name in FONT_TOKENS:
        fams = _families(value)
        if not fams or fams[-1].strip('"\'') not in GENERIC_FAMILIES:
            return bad("end the stack with a generic family (%s)"
                       % ", ".join(GENERIC_FAMILIES[:4]))
        return []
    if name in SHADOW_TOKENS:
        return [] if low == "none" or "light-dark(" in low else bad(
            "give a light and a dark shadow colour with light-dark(), "
            "or none")
    return []  # FREE_COLOUR_TOKENS: any colour


def _font_problems(where, theme_id, css, static):
    out, total = [], 0
    faces = font_faces(css)
    fonts_dir = os.path.join(themes_dir(static), FONTS)
    if re.search(r"url\(", _strip_comments(css)) and not faces:
        out.append("%s: url() is only for @font-face src" % where)
    for family, files in faces:
        if not family:
            out.append("%s: an @font-face has no font-family" % where)
        if not files:
            out.append('%s: @font-face %r: src must be url("/themes/fonts/'
                       '%s-<name>.woff2") format("woff2")'
                       % (where, family, theme_id))
        for name in files:
            path = os.path.join(fonts_dir, name)
            if not name.startswith(theme_id + "-") or not name.endswith(".woff2"):
                out.append("%s: font file %r must be named %s-<name>.woff2"
                           % (where, name, theme_id))
            elif not os.path.isfile(path):
                out.append("%s: font file themes/fonts/%s is missing"
                           % (where, name))
            else:
                size = os.path.getsize(path)
                total += size
                if size > FONT_FILE_MAX:
                    out.append("%s: themes/fonts/%s is %d KB (max %d KB)"
                               % (where, name, size // 1024,
                                  FONT_FILE_MAX // 1024))
    if total > THEME_FONTS_MAX:
        out.append("%s: fonts total %d KB (max %d KB)"
                   % (where, total // 1024, THEME_FONTS_MAX // 1024))
    if faces and not any(os.path.isfile(os.path.join(
            fonts_dir, "%s-%s" % (theme_id, n))) for n in LICENCE_NAMES):
        out.append("%s: bundled fonts need their licence as themes/fonts/"
                   "%s-LICENSE.txt (or -OFL.txt)" % (where, theme_id))
    return out


# ------------------------------------------------------------ the default

def default_tokens(static=STATIC_DIR):
    """Every token the default theme sets (app.css and css/*.css :root
    blocks), as {token: value}."""
    texts = [os.path.join(static, "app.css")] + [
        os.path.join(static, u.lstrip("/")) for u in
        board_assets.stylesheets(static)]
    toks = {}
    for path in texts:
        with open(path, encoding="utf-8") as f:
            css = _strip_comments(f.read())
        for body in re.findall(r":root\s*\{([^}]*)\}", css):
            toks.update(declarations(body))
    return toks


def default_colours(static=STATIC_DIR):
    """The default theme's colour tokens, as {"light": {...}, "dark": {...}}."""
    return colours(default_tokens(static))


# ------------------------------------------------------------ the list

PREVIEW = ("bg", "lane", "card", "fg", "muted", "line", "border", "accent",
           "accent-fg", "accent-soft", "focus", "you", "blocked", "live",
           "warn", "p0", "p1", "p2")
# The type and shape a picker's preview card draws with (its "style": the
# font stacks and two corner radii, the default's where a theme sets none;
# a theme without --font-heading has headings in its body font).
PREVIEW_STYLE = ("font-body", "font-heading", "radius-md", "radius-lg")


def preview_style(toks, base):
    """{token: value} of PREVIEW_STYLE for a theme's tokens over the
    default's ``base`` tokens."""
    out = {}
    for k in PREVIEW_STYLE:
        v = toks.get(k) or base.get(k) or ""
        if "var(" in v:
            v = ""
        out[k] = v
    if not out["font-heading"]:
        out["font-heading"] = out["font-body"]
    return out


def _entry(man, cols, fonts, style):
    return {
        "id": man["id"], "name": man["name"], "author": man["author"],
        "licence": man["licence"], "credit": man.get("credit", ""),
        "description": man["description"], "fonts": fonts,
        "preview": dict({mode: {k: cols[mode][k] for k in PREVIEW if k in cols[mode]}
                         for mode in ("light", "dark")}, style=style),
    }


def listing(static=STATIC_DIR):
    """Every theme that keeps the contract, the default first, then by
    name: ``[{id, name, author, licence, credit, description, fonts,
    preview: {light: {token: hex}, dark: {...}, style: {token: value}}}]``
    (``style``: PREVIEW_STYLE). A broken file is left out
    (tests/test_themes.py says why)."""
    base_toks = default_tokens(static)
    base = colours(base_toks)
    out = [_entry(DEFAULT_MANIFEST, base, [], preview_style({}, base_toks))]
    rows = []
    for tid in theme_ids(static):
        css = read(tid, static)
        if problems(tid, css, static):
            continue
        toks = tokens(css, tid)
        cols = colours(toks)
        merged = {m: dict(base[m], **cols[m]) for m in ("light", "dark")}
        rows.append(_entry(manifest(css), merged,
                           sorted({f for f, _ in font_faces(css)}),
                           preview_style(toks, base_toks)))
    return out + sorted(rows, key=lambda r: r["name"].lower())


def check_choice(value, static=STATIC_DIR):
    """``value`` as a theme pick (the ``board.theme-name`` pref): the id of
    a listed theme or ``default``; ValueError naming the themes otherwise."""
    ids = [r["id"] for r in listing(static)]
    if value not in ids:
        raise ValueError("unknown theme %s; the themes are: %s"
                         % (json.dumps(value), ", ".join(ids)))
    return value
