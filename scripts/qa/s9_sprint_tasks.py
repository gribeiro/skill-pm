"""Print the tasks delivered in a sprint (retro.done): slug, squad, title.

Read-only: runs `pm sprint show NAME --json`. Used by the Sprint 9 report
(docs/qa/sprint-9.md) to make sure every delivered task has a row.
Usage: python3 scripts/qa/s9_sprint_tasks.py ["Sprint 9"] [--defs]
  --defs  also print each task's detail (done definition)
"""
import json
import subprocess
import sys


def main(argv):
    defs = "--defs" in argv
    names = [a for a in argv if a != "--defs"]
    sprint = names[0] if names else "Sprint 9"
    out = subprocess.run(["pm", "sprint", "show", sprint, "--json"],
                         capture_output=True, text=True)
    if out.returncode:
        print("ERROR:", out.stdout + out.stderr)
        return 1
    data = json.loads(out.stdout)
    done = (data.get("retro") or {}).get("done") or []
    print("%s: %s (%d delivered)" % (data.get("name", sprint),
                                     data.get("goal", ""), len(done)))
    for i, t in enumerate(done, 1):
        if isinstance(t, str):
            # retro.done is a list of slugs: look each one up.
            got = subprocess.run(["pm", "task", "show", t, "--json"],
                                 capture_output=True, text=True)
            t = json.loads(got.stdout) if got.returncode == 0 else {
                "slug": t, "title": "ERROR: " + got.stdout + got.stderr}
        print("%2d %s [%s] %s" % (i, t.get("slug"), t.get("squad") or "-",
                                  t.get("title")))
        if defs:
            print("    ", (t.get("detail") or "").replace("\n", " ")[:600])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
