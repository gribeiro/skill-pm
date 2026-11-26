"""The board's static files as the server serves them, worked out from the
directory like the server does (pmtool/board_assets.py), so no test pins a
list that every new feature would have to edit."""
import os

from pmtool import board_assets

STATIC = board_assets.STATIC_DIR
# app.js first (the entry), then every module /modules.js imports.
MODULES = ("app.js",) + tuple(board_assets.modules())
# Classic scripts loaded with their own tag, outside the module graph.
SCRIPTS = tuple(board_assets.classic_scripts())


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def served(name):
    """A static file as the page gets it: "index.html" is the served page,
    "app.css" every stylesheet in cascade order; anything else as on disk.
    The board tests read the page and its CSS through this."""
    if name == "index.html":
        return page()
    if name == "app.css":
        return css()
    return read(name)


def css():
    """app.css then every static/css/*.css file, in cascade order: what the
    page loads, as one text."""
    return "".join(read(u.lstrip("/")) for u in
                   ["/app.css"] + board_assets.stylesheets())


def page():
    """index.html as served (stylesheets, preloads, shortcuts filled in)."""
    return board_assets.index_html()


FEATURE_RE = None


def features():
    """{name: (module, order, the feature({...}) call's text)} for every
    module that registers with feature() (state.js)."""
    import re
    global FEATURE_RE
    FEATURE_RE = FEATURE_RE or re.compile(
        r'^feature\(\{ name: "([\w-]+)", order: (\d+)\b(.*?)\}\);$', re.M | re.S)
    out = {}
    for name in MODULES:
        for m in FEATURE_RE.finditer(read(name)):
            assert m.group(1) not in out, "feature %r registered twice" % m.group(1)
            out[m.group(1)] = (name, int(m.group(2)), m.group(0))
    return out


def chain(key=None):
    """Feature names in the order app.js runs `key` (bind() when None)."""
    import re
    rows = []
    for name, (_, order, text) in features().items():
        hook = key or "bind"
        if not re.search(r"\b%s: " % hook, text):
            continue
        m = re.search(r"\b%sOrder: (\d+)" % hook, text) if key else None
        rows.append((int(m.group(1)) if m else order, name))
    return [n for _, n in sorted(rows)]
