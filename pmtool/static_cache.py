"""How ``pm serve`` lets the browser keep the board's static files.

The board is about 340 plain files (ES modules, stylesheets, themes,
fonts), loaded on every page load. They used to be sent in full every
time with ``Cache-Control: no-store``. They now go out with validators:

* ``Cache-Control: no-cache``: the browser may keep a copy but must ask
  the server before using it;
* a strong ``ETag`` made from the bytes sent (a hash of the body read for
  this request, never of a name, size or time);
* a request whose ``If-None-Match`` names the current tag gets ``304 Not
  Modified`` and no body.

So a reload with unchanged code moves no file bodies, and after pm's code
changes (a merge, ``pm update``, the server restarting itself on new
code) the next load or reload gets the new files: every file is checked
against what is on disk *now*. Lifetimes (``max-age``, ``immutable``) are
not used for that reason, and neither are hashed URLs (the modules import
each other by plain path: that would need an import map, an inline script
the page's CSP refuses).

Back and Forward. On a history navigation browsers may use stored copies
*without* asking, ``no-cache`` or not, while the page itself, never
stored, comes fresh. Chrome did so for modules, stylesheets and the
classic scripts, from its disk cache and its in-memory cache, even with
``must-revalidate`` or ``Vary`` (measured; the in-memory cache ignores a
``Vary: Cookie``). After a code change that would be a new page with old
modules. So the page carries ``<meta name="pm-static" content="<mark>">``
(:func:`mark`: changes whenever a file the page can load changes), and
theme.js, the first script in the page, compares it with the mark this
tab last loaded (sessionStorage). On a Back/Forward load with another
mark it stops the page before any module runs and reloads it; a reload
asks for every file. With the same mark, the stored copies are the files
on disk, so they are used as they are.

What follows the rule: every file under ``pmtool/static/`` but the page,
the generated ``/modules.js`` (tagged by its generated text) and a mounted
plugin's ``/x/<plugin>/...`` files. Deliberately left ``no-store``: the
page itself (``index.html`` and every page route that serves it), because
it carries the server's write token (a browser cache must not keep it,
and a restarted server has a new one) and the mark; every API answer; the
LAN login page. Each request still goes through the Host, LAN and plugin
checks before it gets here.
"""

import hashlib
import html as _html
import os
import re

CACHE_CONTROL = "no-cache"
MARK_META = "pm-static"


def etag(body):
    """The strong entity tag for ``body`` (bytes), quoted."""
    return '"%s"' % hashlib.blake2b(body, digest_size=16).hexdigest()


def matches(if_none_match, tag):
    """True if an ``If-None-Match`` header value names ``tag`` (weak
    comparison, as RFC 9110 asks for this header; ``*`` matches)."""
    if not if_none_match:
        return False
    for part in if_none_match.split(","):
        part = part.strip()
        if part == "*":
            return True
        if part.startswith("W/"):
            part = part[2:]
        if part == tag:
            return True
    return False


def send(handler, body, content_type):
    """Answer a GET or HEAD for a static file whose bytes are ``body``:
    304 with no body when the browser's copy is current, else 200."""
    tag = etag(body)
    fresh = matches(handler.headers.get("If-None-Match"), tag)
    handler._send(304 if fresh else 200, body, content_type, {"ETag": tag},
                  cache=CACHE_CONTROL)


def _roots(static):
    """The folders the page's files come from: ``static`` and each
    mounted plugin's ``static`` (named, so mounting one changes the
    mark)."""
    out = [("", static)]
    try:
        from pmtool.plugins import board as plugin_board
        k = plugin_board.server_kernel()
        for name in sorted(k.mounted if k is not None else ()):
            out.append((name, os.path.join(k.plugins[name].root, "static")))
    except Exception:
        pass
    return out


def mark(static):
    """A short hash of every servable file's path, size, inode and change
    times: a write, a replace (git checkout, a merge) or a new or removed
    file changes it. Stat calls only (a few ms for the board's files)."""
    h = hashlib.blake2b(digest_size=8)
    for name, root in _roots(static):
        h.update(b"\x01%s\n" % name.encode("utf-8"))
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                             and d != "__pycache__")
            for n in sorted(files):
                if n.startswith("."):
                    continue
                full = os.path.join(dirpath, n)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                h.update(("%s\0%d\0%d\0%d\0%d\n" % (
                    os.path.relpath(full, root), st.st_size, st.st_ino,
                    st.st_mtime_ns, st.st_ctime_ns)).encode("utf-8"))
    return h.hexdigest()


def with_mark(page, static):
    """``page`` (index.html as served) with the mark's ``<meta>`` right
    after its charset line, before theme.js, which reads it."""
    tag = '<meta name="%s" content="%s">' % (MARK_META,
                                              _html.escape(mark(static)))
    m = re.search(r"<meta charset=[^>]*>", page, re.I)
    if m is None:
        raise ValueError("index.html has no <meta charset> line")
    return page[:m.end()] + "\n" + tag + page[m.end():]
