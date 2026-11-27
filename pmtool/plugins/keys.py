"""The board's own keys, for plugins (docs/plugins/authoring.md, "Keys").

A plugin's ``board.shortcut({key})`` runs only when the board's own
handlers leave the key alone, so a plugin key the board uses (on a focused
card, on a page, ...) is overridden there. The board's keys are the ones
its shortcuts dialog lists, ``static/shortcuts/*.html``
(:func:`pmtool.board_assets.shortcut_sections`); this module derives the
plain keys (a letter or digit with no modifier) and the letters after G
from them, for ``GET /api/plugins`` (``reserved_keys``) and
``pm plugin doctor`` (a ``key_clash`` problem).

A plugin's keys are what its manifest declares in ``provides.keys``
(``"y"`` for a plain key, ``"g y"`` for G then Y) plus the literal keys
its board modules pass to ``board.shortcut`` / ``board.goKey``.
Standard library only.
"""

import html
import os
import re

from pmtool import board_assets

KBD_RE = re.compile(r"<kbd>(.*?)</kbd>")
TAG_RE = re.compile(r"<[^>]+>")
DT_RE = re.compile(r"^<dt>(.*?)</dt>\s*<dd>(.*?)</dd>")
KEY_RE = re.compile(r"^[a-z0-9]$")
# board.shortcut({key: "y", ...}) / board.goKey({key: "y", ...}) in a module.
CALL_RE = re.compile(r"\.(shortcut|goKey)\(\s*\{[^}]*?\bkey\s*:\s*[\"']([A-Za-z0-9])[\"']")


def _text(s):
    return " ".join(html.unescape(TAG_RE.sub("", s)).split())


def _keys_of(dt):
    """(plain, go) keys named by one ``<dt>``: a letter or digit kbd that
    isn't after ``+`` (a modifier) and isn't the second key of ``G then``;
    ``<kbd>1</kbd>&ndash;<kbd>5</kbd>`` is 1 to 5."""
    plain, go = [], []
    parts = KBD_RE.split(dt)  # text, kbd, text, kbd, ...
    for i in range(1, len(parts), 2):
        k = html.unescape(parts[i]).strip().lower()
        if not KEY_RE.match(k):
            continue
        before = _text(parts[i - 1]).rstrip()
        prev = html.unescape(parts[i - 2]).strip().lower() if i >= 3 else ""
        if before.endswith("+"):
            continue
        if before.endswith("then") and prev == "g":
            go.append(k)
            continue
        if html.unescape(parts[i - 1]).strip() in ("–", "-") and \
                plain and plain[-1].isdigit() and k.isdigit():
            plain.extend(str(n) for n in range(int(plain[-1]) + 1, int(k) + 1))
            continue
        plain.append(k)
    return plain, go


def reserved_keys(static=None):
    """``{"keys": [{key, where: [section, ...]}], "go_keys": [{key,
    what}]}``, sorted by key: the board's plain keys with the dialog
    sections they work in, and the letters taken after G."""
    static = static or board_assets.STATIC_DIR
    keys, go = {}, {}
    for _, title, entries in board_assets.shortcut_sections(static):
        where = _text(title)
        for line in entries:
            m = DT_RE.match(line)
            if not m:
                continue
            plain, after_g = _keys_of(m.group(1))
            for k in plain:
                keys.setdefault(k, [])
                if where not in keys[k]:
                    keys[k].append(where)
            for k in after_g:
                go.setdefault(k, _text(m.group(2)))
    return {"keys": [{"key": k, "where": keys[k]} for k in sorted(keys)],
            "go_keys": [{"key": k, "what": go[k]} for k in sorted(go)]}


def plugin_keys(manifest, root):
    """``{"y", "g y", ...}``: the keys a plugin declares in
    ``provides.keys`` plus the literal keys its board modules register."""
    out = set(manifest.provides.get("keys") or []) if manifest else set()
    for rel in (manifest.provides.get("static") or []) if manifest else []:
        try:
            with open(os.path.join(root, "static", rel), encoding="utf-8",
                      errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for kind, k in CALL_RE.findall(text):
            out.add(("g " if kind == "goKey" else "") + k.lower())
    return out


def clashes(manifest, root, reserved=None):
    """``[message, ...]``: the plugin's keys that the board uses itself."""
    reserved = reserved or reserved_keys()
    plain = {r["key"]: r["where"] for r in reserved["keys"]}
    go = {r["key"]: r["what"] for r in reserved["go_keys"]}
    out = []
    for k in sorted(plugin_keys(manifest, root)):
        if k.startswith("g "):
            letter = k[2:]
            if letter in go:
                out.append("G then %s is the board's (%s)"
                           % (letter.upper(), go[letter]))
        elif k in plain:
            out.append("key %s is the board's (%s): the board's handler "
                       "wins there" % (k.upper(), ", ".join(plain[k])))
    return out
