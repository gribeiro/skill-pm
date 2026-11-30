"""Which widths of a Chrome width sweep need a fresh page load.

A sweep that reloads the page at every width spends most of its time on
loads (about 1.5 s each under load: chrome-sweep-cost). Between two
widths, the board's layout changes by CSS alone, except where its
JavaScript reads the width: the ``matchMedia`` queries in
pmtool/static/*.js (phone.js PHONE_QUERY and FOLD_QUERY, filters-order.js
LINKS_QUERY, nav-room.js DESKTOP_QUERY...) decide at load what the page
builds and where it moves things. So:

- widths on the same side of every such query are a **band**: in a band,
  resizing the page (``Emulation.setDeviceMetricsOverride``) is the same
  test as reloading it, because the CSS is recomputed and the only
  JavaScript that runs is what runs on resize anyway (nav-room.js's
  fitNav, which starts again from no step every time, and the
  ResizeObservers);
- the first width of each band is a fresh load, so the code path a page
  takes at load is what is tested at every JavaScript breakpoint.

The breakpoints are read from the static files, so a new width query in
the board's JavaScript adds a band by itself. A test that changes the page
after loading it (counts, an extra link) must undo or redo that around a
resize itself if a JavaScript measure would see it (see
test_board_fixes_s13.TestPluginLinkPhoneInChrome)."""
import functools
import pathlib
import re

STATIC = pathlib.Path(__file__).resolve().parent.parent / "pmtool" / "static"
WIDTH_QUERY = re.compile(r"\(\s*(min|max)-width\s*:\s*(\d+(?:\.\d+)?)(px|r?em)\s*\)")


def boundaries(static=STATIC):
    """Sorted [(kind, px)] of every width media query in the JavaScript
    under ``static`` (em and rem count as 16 px)."""
    found = set()
    for p in sorted(pathlib.Path(static).rglob("*.js")):
        for kind, n, unit in WIDTH_QUERY.findall(p.read_text(encoding="utf-8", errors="replace")):
            found.add((kind, float(n) * (16 if unit != "px" else 1)))
    return sorted(found, key=lambda q: (q[1], q[0]))


@functools.lru_cache(maxsize=None)
def _default():
    return tuple(boundaries())


def band(w, queries=None):
    """The answers of every JavaScript width query at ``w`` CSS px: two
    widths with the same answers are in the same band."""
    qs = _default() if queries is None else queries
    return tuple(w <= px if kind == "max" else w >= px for kind, px in qs)


def steps(widths, queries=None):
    """[(w, fresh)] for ``widths`` in their order: ``fresh`` is True where
    the page must be loaded again (the first width, and each width whose
    band differs from the one before), False where resizing is enough."""
    out, last = [], None
    for w in widths:
        b = band(w, queries)
        out.append((w, b != last))
        last = b
    return out


SETTLED = """new Promise(done => {
  const want = %d, t0 = performance.now();
  (function check() {
    const at = matchMedia('(min-width: ' + want + 'px) and (max-width: ' + want + 'px)').matches;
    if (at || innerWidth === want || performance.now() - t0 > 2000) {
      // Two frames; a timer too, in case a starved renderer gives none
      // (the CDP call waiting on this promise has no deadline of its own).
      requestAnimationFrame(() => requestAnimationFrame(() => done(innerWidth)));
      setTimeout(() => done(innerWidth), 1500);
    } else setTimeout(check, 16);
  })(); })"""


def settle(b, w):
    """Wait until the page has the width ``w`` and two frames have passed
    (resize listeners and ResizeObservers run in the first). Returns the
    page's innerWidth; a caller asserts on what it measures next."""
    return b.js(SETTLED % w)


def resize(b, w, h=900, scale=1, mobile=False):
    """Resize the loaded page (the metrics a test's size() sets, touch
    left as it is) and :func:`settle`."""
    b.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
               deviceScaleFactor=scale, mobile=mobile)
    return settle(b, w)
