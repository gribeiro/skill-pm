# qa-s18-report: the steps of test_board_s14.PluginRenderHook, printed.
#   python3 scripts/qa/s14_board_lib.py OUTDIR py:scripts/qa/s18_report_s14_hook_probe.py
PARTS = ("({panel: !!document.querySelector('.qa-main-panel'),"
         " button: !!document.getElementById('qa-head-btn'),"
         " chip: [...document.querySelectorAll('#board .card *')].some(n => n.textContent.trim() === 'qa-field')})")
print("off:", h.api("PUT", "/api/plugins/qa-panels", {"enabled": False})[0])
h.size("1440", "light")
h.goto("/", project=s13.FLEET)
h.wait("!!document.querySelector('#board .card')", what="cards")
time.sleep(1.5)
print("drawn, plugin off:", h.js(PARTS))
print("on:", h.api("PUT", "/api/plugins/qa-panels", {"enabled": True})[0])
h.js("import('/plugins.js').then(m => m.loadPlugins()), 1")
t0 = time.monotonic()
for _ in range(40):
    got = h.js(PARTS)
    if got["chip"]:
        break
    time.sleep(0.25)
print("mounted after %.1f s:" % (time.monotonic() - t0), got)
for t in (1, 5, 10):
    time.sleep(t)
    print("then +%d s:" % t, h.js(PARTS))
h.js("import('/core.js').then(m => m.ui.render()), 1")
time.sleep(1)
print("after one ui.render():", h.js(PARTS))
