#!/usr/bin/env python3
"""Sprint 12 pages QA probes (qa-s12-board-pages): one-off looks at the
board on ``s12_pages_lib.seed_s12`` (temp PM_DB / PM_HOME, BoardServer,
headless Chrome, the fake assistant).

    python3 scripts/qa/s12_pages_probe.py OUTDIR WHAT [WHAT...]

WHAT:
  js:PATH:EXPR                 print EXPR evaluated on PATH at 1440 light.
  shot:PATH:W[:THEME[:touch]]  screenshot PATH at width W, print its layout.
  tabs:PATH[:N]                Tab N times (default 30) from the top of PATH.
  py:FILE                      exec FILE with ``h`` (the Harness), ``qa``
                               (board_pages_qa) and ``lib`` (s12_pages_lib).

Never touches the real DB or the board on 8765; no model is called.
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import board_pages_qa as qa  # noqa: E402
import s12_pages_lib as lib  # noqa: E402


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    out = pathlib.Path(argv[0]).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with lib.harness(out) as h:
        h.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=lib.WRITES_JS)
        for what in argv[1:]:
            kind, _, rest = what.partition(":")
            if kind == "js":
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
            elif kind == "tabs":
                path, _, n = rest.partition(":")
                h.goto(path, "1440", "light")
                for i, f in enumerate(qa.tab_walk(h, int(n or 30))):
                    print(i, f.get("desc"), repr(f.get("name")), "ring" if f.get("ring") else "NO RING")
            elif kind == "py":
                code = pathlib.Path(rest).read_text()
                exec(compile(code, rest, "exec"), {"h": h, "qa": qa, "lib": lib, "json": json,
                                                   "print": print})
            else:
                print("unknown:", what)
        print("errors:", h.errors())
        for n in h.notes:
            print("note:", n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
