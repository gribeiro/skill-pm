"""Example pm plugin `hello`, the starting point for plugin authors.

It greets every new task and shows what it did, once per extension point:

- ``pm hello [NAME]``             a CLI command
- ``task_add`` events             an event hook, run after the commit
- ``GET /api/x/hello/greeted``    an API route on the board server
- ``static/hello.js``             a board module: a card chip, a
                                  command-menu entry, keys, and a page
                                  (/hello) with a header link

Every registration must be declared in ``pm-plugin.json`` (``provides``).
Guide: docs/plugins/authoring.md.
"""

import json
import os


def setup(api):
    def greetings_file():
        # <pm home>/plugin-data/hello/, never the plugin directory itself
        # (that would change the plugin's digest).
        return os.path.join(api.data_dir, "greeted.jsonl")

    def greeted(project=None):
        try:
            with open(greetings_file(), encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            rows = []
        return [r for r in rows if project in (None, r["project"])]

    # pm hello [NAME]: handler(ctx, args) -> (data for --json, text).
    def cmd_hello(ctx, args):
        n = len(greeted(ctx.project))
        return ({"name": args.name, "project": ctx.project, "greeted": n},
                "Hello, %s! %d new task(s) greeted in %s."
                % (args.name, n, ctx.project))

    def configure(parser):
        parser.add_argument("name", nargs="?", default="world",
                            help="who to greet (default: world)")

    # Runs once per committed task_add event, in the process that wrote it
    # (a `pm task add`, or the board server for a task added on the board).
    def on_task_add(hctx, event):
        row = {"task_id": event["task_id"], "project": event["project"],
               "slug": event["data"].get("slug"), "ts": event["ts"]}
        with open(greetings_file(), "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        api.log("greeted %s" % event["task_id"])

    # GET /api/x/hello/greeted[?project=NAME]: returns a JSON value (200).
    def route_greeted(req):
        return {"greeted": greeted(req.query.get("project") or None)}

    api.command("hello", cmd_hello, "say hello (example plugin)",
                configure=configure)
    api.on_event("task_add", on_task_add)
    api.route("GET", "greeted", route_greeted)
