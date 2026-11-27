#!/usr/bin/env python3
"""Generate the ServicePM logo files from the colour tokens in app.css.

Usage:
    scripts/logo.py --check [--css PATH] [--out DIR]
    scripts/logo.py --write [--css PATH] [--out DIR]

The shapes live here once: the mark (a tile with an S drawn as a work path
through three lanes, ending in a dot) and the drawn wordmark (one stroked
path). The colours come from the ``:root`` tokens of
``pmtool/static/app.css`` (read with ``scripts/contrast_check.py``'s
parser): the tile is ``--accent``, the S and the dot ``--accent-fg``, the
wordmark ``--fg``. It writes four files to ``pmtool/static`` (or ``--out``):

- ``favicon.svg``: the mark, following the OS theme (``color-scheme`` and
  ``light-dark()``, after a plain light fallback for older renderers);
- ``logo.svg``: the mark and the wordmark, following the OS theme;
- ``logo-light.svg`` / ``logo-dark.svg``: the same with fixed light or dark
  colours (the README's ``<picture>``).

``--write`` (re)writes them; ``--check`` writes nothing and exits 1 with a
summary of what differs (colours, then any other change) when a file on
disk is not what this script generates. ``scripts/check.sh`` runs
``--check``. Output is byte-stable: fixed attribute order, one line, a
newline at the end. Standard library only.
"""

import argparse
import importlib.util
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
STATIC = ROOT / "pmtool" / "static"

_spec = importlib.util.spec_from_file_location("contrast_check", HERE / "contrast_check.py")
contrast_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contrast_check)

TITLE = "ServicePM"
SVG_NS = "http://www.w3.org/2000/svg"

# The mark, in a 32 x 32 box: (element, attributes in output order).
MARK = [
    ("rect", [("class", "t"), ("width", "32"), ("height", "32"), ("rx", "7")]),
    ("path", [("class", "f"), ("d", "M24 8H12a4 4 0 0 0 0 8h8a4 4 0 0 1 0 8h-4"),
              ("fill", "none"), ("stroke-width", "4"), ("stroke-linecap", "round")]),
    ("circle", [("class", "d"), ("cx", "9"), ("cy", "24"), ("r", "3")]),
]
# The wordmark "ServicePM", drawn as one stroked path to the right of the mark.
WORDMARK = [
    ("path", [("class", "w"), ("d", (
        "M54.75 7.75H47.88A4.12 4.12 0 0 0 47.88 16H50.62A4.12 4.12 0 0 1 50.62 24.25H43.75"
        "M60.25 18.5H71.75A5.75 5.75 0 1 0 70.4 22.2"
        "M77.25 24.25V17.25A4.5 4.5 0 0 1 81.75 12.75H83.25"
        "M88.25 12.75L93.25 24.25L98.25 12.75"
        "M103.75 12.75V24.25M103.75 7.5h0"
        "M119.27 14.65A5.75 5.75 0 1 0 119.27 22.35"
        "M124.77 18.5H136.27A5.75 5.75 0 1 0 134.93 22.2"
        "M142.27 24.25V7.75H146.27A4.38 4.38 0 0 1 146.27 16.5H142.27"
        "M156.15 24.25V7.75L162.65 19.25L169.15 7.75V24.25")),
        ("fill", "none"), ("stroke-width", "3.5"), ("stroke-linecap", "round"),
        ("stroke-linejoin", "round")]),
]
LOCKUP_BOX = [("viewBox", "0 0 170.9 32"), ("width", "342"), ("height", "64")]
MARK_BOX = [("viewBox", "0 0 32 32")]

# CSS class: (property, token). The S is stroked, the dot filled, both accent-fg.
MARK_CLASSES = [("t", "fill", "accent"), ("f", "stroke", "accent-fg"),
                ("d", "fill", "accent-fg")]
WORD_CLASSES = [("w", "stroke", "fg")]

# file name: (box, shapes, classes, theme: "light", "dark" or None for both)
FILES = {
    "favicon.svg": (MARK_BOX, MARK, MARK_CLASSES, None),
    "logo.svg": (LOCKUP_BOX, MARK + WORDMARK, MARK_CLASSES + WORD_CLASSES, None),
    "logo-light.svg": (LOCKUP_BOX, MARK + WORDMARK, MARK_CLASSES + WORD_CLASSES, "light"),
    "logo-dark.svg": (LOCKUP_BOX, MARK + WORDMARK, MARK_CLASSES + WORD_CLASSES, "dark"),
}
HEX_RE = re.compile(r"#[0-9a-f]{3,8}\b", re.I)


def short_hex(value):
    """#ffffff -> #fff (lower case); other values unchanged."""
    v = value.lower()
    if len(v) == 7 and v[1] == v[2] and v[3] == v[4] and v[5] == v[6]:
        return "#" + v[1] + v[3] + v[5]
    return v


def tokens(css_text):
    """{"light": {name: hex}, "dark": {...}} for the tokens the logo uses."""
    themes = contrast_check.themes(css_text)
    names = {tok for _, _, tok in MARK_CLASSES + WORD_CLASSES}
    for theme in ("light", "dark"):
        missing = sorted(names - set(themes[theme]))
        if missing:
            raise ValueError("app.css: no %s value for %s" % (
                theme, ", ".join("--" + n for n in missing)))
    return {t: {n: short_hex(themes[t][n]) for n in names} for t in ("light", "dark")}


def _style(classes, colours, theme):
    if theme:
        rules = [".%s{%s:%s}" % (cls, prop, colours[theme][tok]) for cls, prop, tok in classes]
        return "".join(rules)
    rules = ["svg{color-scheme:light dark}"]
    for cls, prop, tok in classes:
        lt, dk = colours["light"][tok], colours["dark"][tok]
        rules.append(".%s{%s:%s;%s:light-dark(%s,%s)}" % (cls, prop, lt, prop, lt, dk))
    return "".join(rules)


def _attrs(pairs):
    return "".join(' %s="%s"' % (k, v) for k, v in pairs)


def render(name, colours):
    """The bytes of one logo file."""
    box, shapes, classes, theme = FILES[name]
    out = ['<svg xmlns="%s"%s>' % (SVG_NS, _attrs(box)),
           "<title>%s</title>" % TITLE,
           "<style>%s</style>" % _style(classes, colours, theme)]
    out += ["<%s%s/>" % (tag, _attrs(attrs)) for tag, attrs in shapes]
    out.append("</svg>\n")
    return "".join(out).encode("utf-8")


def generate(css_text):
    """{file name: bytes} for all four files."""
    colours = tokens(css_text)
    return {name: render(name, colours) for name in FILES}


def describe(name, old, new):
    """One or more lines saying how the file on disk differs."""
    if old is None:
        return ["%s: missing" % name]
    o, n = old.decode("utf-8", "replace"), new.decode("utf-8")
    lines = []
    oc = [h.lower() for h in HEX_RE.findall(o)]
    nc = HEX_RE.findall(n)
    if oc != nc:
        lines.append("%s: colours %s, tokens give %s" % (
            name, " ".join(dict.fromkeys(oc)) or "(none)", " ".join(dict.fromkeys(nc))))
    if HEX_RE.sub("#", o) != HEX_RE.sub("#", n):
        at = next((i for i, (a, b) in enumerate(zip(o, n)) if a != b), min(len(o), len(n)))
        lines.append("%s: shapes or markup differ from byte %d: on disk %r, generated %r" % (
            name, at, o[max(0, at - 20):at + 40], n[max(0, at - 20):at + 40]))
    return lines or ["%s: differs" % name]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true",
                      help="exit 1 if the files differ from the generated ones")
    mode.add_argument("--write", action="store_true", help="write the files")
    ap.add_argument("--css", type=pathlib.Path, default=contrast_check.CSS,
                    help="stylesheet with the :root tokens (default: app.css)")
    ap.add_argument("--out", type=pathlib.Path, default=STATIC,
                    help="folder of the logo files (default: pmtool/static)")
    args = ap.parse_args(argv)
    try:
        files = generate(args.css.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print("logo: %s" % e, file=sys.stderr)
        return 2
    if args.write:
        args.out.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            path = args.out / name
            if not path.exists() or path.read_bytes() != data:
                path.write_bytes(data)
                print("wrote %s" % path)
        return 0
    problems = []
    for name, data in files.items():
        path = args.out / name
        old = path.read_bytes() if path.exists() else None
        if old != data:
            problems += describe(name, old, data)
    if problems:
        print("\n".join(problems))
        print("The logo files differ from the tokens in %s: run scripts/logo.py --write"
              % args.css.name)
        return 1
    print("ok: %d logo files match the tokens" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
