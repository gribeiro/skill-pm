"""Print the done definitions (detail + notes) of the Sprint 9 CLI tasks.

Read-only: runs `pm task show <slug> --json` for each slug.
Usage: python3 scripts/qa/s9_cli_defs.py [slug ...]
"""
import json
import subprocess
import sys

SLUGS = """storage-foundations tests-faster conflict-free-lists merge-train
plugins-design plugins-kernel plugins-xs-readme plugins-trust-gaps
test-fail-shadow task-labels triage-inbox task-relations task-templates
task-auto-archive sprint-updates model-registry worker-runner plugins-cli
plugins-hooks plugins-xs-design-questions plugins-xs-wiring
plugins-core-wiring plugins-xs-builtin-choice plugins-example
plugins-builtin qa-on-sprint-close merge-off-main rename-to-servicepm
project-rename-command feed-quiet-prefs assistant-test-flake
liveness-ps-failure""".split()


def main(argv):
    for slug in argv or SLUGS:
        out = subprocess.run(["pm", "task", "show", slug, "--json"],
                             capture_output=True, text=True)
        if out.returncode:
            print("=== %s: ERROR %s" % (slug, out.stdout + out.stderr))
            continue
        t = json.loads(out.stdout)
        print("=== %s [%s] %s" % (slug, t.get("status"), t.get("title")))
        print("DETAIL:", t.get("detail"))
        if t.get("notes"):
            print("NOTES:", t.get("notes"))
        print()


if __name__ == "__main__":
    main(sys.argv[1:])
