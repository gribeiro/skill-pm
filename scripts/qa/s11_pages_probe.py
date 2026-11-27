#!/usr/bin/env python3
"""Sprint 11 pages QA probes (qa-s11-board-pages): one-off looks at the
board with the pages harness (temp PM_DB, BoardServer, headless Chrome).

    python3 scripts/qa/s11_pages_probe.py OUTDIR WHAT [WHAT...]

WHAT:
  tabs:PATH[:N]   Tab N times (default 30) from the top of PATH at 1440
                  light; print each stop (and where focus leaves the page).
  js:PATH:EXPR    print EXPR evaluated on PATH at 1440 light.
  shot:PATH:W[:THEME[:touch]]   screenshot PATH at width W.

Never touches the real DB or the board on 8765; no model is called (the
fake assistant).
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import board_pages_qa as qa  # noqa: E402


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    out = pathlib.Path(argv[0]).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with qa.Harness(out=out, extra_seed=qa.seed_s10, fake_assistant=True) as h:
        for what in argv[1:]:
            kind, _, rest = what.partition(":")
            if kind == "tabs":
                path, _, n = rest.partition(":")
                h.goto(path, "1440", "light")
                seq = qa.tab_walk(h, int(n or 30))
                for i, f in enumerate(seq):
                    print(i, f.get("desc"), repr(f.get("name")), "inDialog" if f.get("inDialog") else "")
            elif kind == "tabto":
                # tabto:PATH:SELECTOR[:THEME]  Tab until SELECTOR has focus,
                # then print its focus styles and shoot.
                bits = rest.split(":")
                path, sel = bits[0], bits[1]
                theme = bits[2] if len(bits) > 2 else "light"
                h.goto(path, "1440", theme)
                seq = qa.tab_walk(h, 1)
                for _ in range(60):
                    if h.js("document.activeElement.matches(%s)" % json.dumps(sel)):
                        break
                    h.key("Tab")
                print(json.dumps(h.js("""(() => { const a = document.activeElement, s = getComputedStyle(a);
                  return {desc: a.id || a.className, outline: s.outlineStyle + ' ' + s.outlineWidth + ' ' + s.outlineColor,
                          shadow: s.boxShadow, border: s.borderColor, fv: a.matches(':focus-visible')}; })()""")))
                h.js("document.activeElement.scrollIntoView({block: 'center'})")
                print(h.shot("probe-tabto-%s-%s" % (sel.strip("#.").replace(" ", "_"), theme)))
                del seq
            elif kind == "js":
                path, _, expr = rest.partition(":")
                h.goto(path, "1440", "light")
                print(json.dumps(h.js(expr), indent=1, default=str))
            elif kind == "shot":
                bits = rest.split(":")
                path, w = bits[0], int(bits[1])
                theme = bits[2] if len(bits) > 2 else "light"
                touch = len(bits) > 3 and bits[3] == "touch"
                h.view_size(w, 900, theme, touch)
                h.goto(path)
                print(h.shot("probe-%s-%d-%s%s" % (path.strip("/").replace("/", "-") or "board", w,
                                                   theme, "-touch" if touch else "")))
                print(json.dumps(h.layout(), default=str))
            else:
                print("unknown:", what)
        for n in h.notes:
            print("note:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
