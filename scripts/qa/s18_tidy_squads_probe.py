# qa-s18-tidy: the Squads page after the board's idle refetch (about 30 s
# on the page with nothing happening, squads-list-board-on-top): does
# anything of the board come back on top of the list (the qa-panels
# plugin's main panel, inserted by board.onRender), and does Tab still walk
# the list? Run through the s18 harness (temp HOME, PM_DB, PM_HOME, free
# port, headless Chrome, the qa-panels plugin):
#   python3 scripts/qa/s18_board_lib.py probe scripts/qa/s18_tidy_squads_probe.py
# (exec'd with h = the Harness, lib = s18_board_lib, json, time).

PANEL = """(() => { const p = document.querySelector('.qa-main-panel');
  const hd = document.querySelector('.page-head');
  const shown = [...document.querySelectorAll('main .wrap > *')].filter(n => n.getClientRects().length)
    .map(n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + (n.className ? '.' + String(n.className).split(' ')[0] : ''));
  return {panel: p ? [Math.round(p.getBoundingClientRect().top), getComputedStyle(p).display] : null,
          head: hd ? Math.round(hd.getBoundingClientRect().top) : null, html: document.documentElement.className,
          shown: shown}; })()"""

for wname in ("1024", "1440"):
    h.size_name(wname, "light")
    lib.SURFACE["squads"][2](h)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 45:
        print(wname, "squads at %2d s" % (time.monotonic() - t0), h.js(PANEL))
        time.sleep(5)
    cands = h.js(lib.MARK_JS % json.dumps(None))
    lib.blur(h)
    walk = lib.tab_walk(h)
    print(wname, "tab walk after 45 s:", {k: walk[k] for k in ("cands", "steps", "missed", "strays")})
