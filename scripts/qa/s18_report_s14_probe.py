# qa-s18-report: does qa-panels mount its panel and header button on the
# fleet project's board as on demo's? Exec'd by
#   python3 scripts/qa/s14_board_lib.py OUTDIR py:scripts/qa/s18_report_s14_probe.py
# with h = the s14 Harness (temp HOME, PM_DB, PM_HOME, port 8937).
LOOK = """(() => ({
  panel: !!document.querySelector('.qa-main-panel'),
  btn: !!document.getElementById('qa-head-btn'),
  layout: !!document.querySelector('main .board-layout'),
  wrap: !!document.querySelector('main .wrap'),
  bar: !!document.querySelector('header.top .bar'),
  cards: document.querySelectorAll('#board .card').length,
  wrapKids: [...(document.querySelector('main .wrap') || {children: []}).children].map(n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + '.' + String(n.className).split(' ')[0]),
  plugins: [...document.querySelectorAll('script, link[data-plugin]')].map(n => n.src || n.href).filter(u => /\\/x\\//.test(u)),
  errors: (document.getElementById('plugin-banner') || {textContent: ''}).textContent.trim().slice(0, 200)
}))()"""
print("api plugins:", [(p.get("name"), p.get("status")) for p in h.api("GET", "/api/plugins")[1].get("plugins", [])])
for project in (lib.P, s13.FLEET):
    h.size("1440", "light")
    h.goto("/", project=project)
    for t in (1, 4, 10, 20):
        time.sleep(t)
        got = h.js(LOOK)
        print(project, "after", t, "s more:", {k: got[k] for k in ("panel", "btn", "layout", "bar", "cards")})
    # one board render by hand (core.js ui.render), as the product's own
    # Insights Chrome test does: does a render run the plugin's onRender?
    h.js("import('/core.js').then(m => m.ui.render()), 1")
    time.sleep(1)
    got = h.js(LOOK)
    print(project, "after one ui.render():", {k: got[k] for k in ("panel", "btn", "layout", "bar", "cards")})
