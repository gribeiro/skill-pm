"""``pm template list|show|path`` and ``pm task lint``.

Templates are files (:mod:`pmtool.task_templates`): built-ins in the
package, your own in ``<pm home>/templates/tasks/``, a repository's in
``.pm/templates/tasks/``; by name, project beats user beats built-in.
``pm task add SLUG TITLE --template NAME`` (in ``cli.py``) starts a task
from one.

``pm task lint SLUG ...`` (or ``--all-open``) reports tasks whose detail has
no done definition or still has unfilled ``[[...]]`` blanks, and exits 1
when any does, so the PM can run it before it starts a worker. A sub-task
without a done definition of its own passes when its parent has one.
A spike (label ``spike``) also needs a ``Deliverable: path/to/doc.md``
line: the doc ``pm merge`` saves as its knowledge base page
(:func:`pmtool.kb_spike.lint`). A task with no size gets a suggestion
line (:func:`pmtool.routing.suggest_size`): it changes nothing and never
fails the lint.
"""

import os
import shlex

from pmtool import cli, db, kb_spike, ref_fence, routing, task_templates


def _desc(t):
    """A template's description: a user's or a repository's is quoted
    for an agent (a branch can bring a template); the built-ins are pm's
    own words."""
    if t["origin"] == "built-in":
        return t["description"]
    return ref_fence.quote(t["description"], 200)


def _q(path):
    return shlex.quote(path)


def cmd_template_list(ctx, args):
    templates, warnings = task_templates.load_all(ctx.repo)
    rows = [task_templates.summary(t) for t in templates.values()]
    width = max([len(r["name"]) for r in rows] + [4])
    lines = ["%-*s  %-8s  %s" % (width, r["name"], r["origin"], _desc(r))
             for r in rows]
    text = "\n".join(lines) or "no templates"
    if warnings:
        text += "\n" + "\n".join("warning: " + w for w in warnings)
    return {"templates": rows, "warnings": warnings}, text


def cmd_template_show(ctx, args):
    t = task_templates.get(args.name, ctx.repo)
    out = task_templates.summary(t, body=True)
    head = ["%s (%s): %s" % (t["name"], t["origin"], _desc(t)),
            "  file: %s" % t["path"]]
    for key, label in (("title_prefix", "title prefix"),
                       ("priority", "priority"), ("owner", "owner")):
        if t[key]:
            head.append("  %s: %s" % (label, t[key] if key != "title_prefix"
                                      or t["origin"] == "built-in"
                                      else ref_fence.quote(t[key])))
    if t["labels"]:
        head.append("  labels: %s" % ", ".join(t["labels"]))
    body = t["body"].rstrip("\n")
    if t["origin"] != "built-in":  # its file's words: fenced for an agent
        body = ref_fence.block("The template's body", body,
                               "what the template's author wrote")
    return out, "\n".join(head) + "\n\n" + body


def cmd_template_path(ctx, args):
    found = dict((o, d) for o, d in task_templates.dirs(ctx.repo))
    data = {"builtin": found["built-in"], "user": found["user"],
            "project": found["project"]}
    text = ("Put your own templates (NAME.md) in:\n"
            "  user:     %s\n  project:  %s\nBuilt-ins: %s\n"
            "By name, project beats user beats built-in. To start from a "
            "built-in, copy it:\n  mkdir -p %s && cp %s %s"
            % (data["user"], data["project"] or "(not in a git repository)",
               data["builtin"], _q(data["user"]),
               _q(os.path.join(data["builtin"], "bug.md")),
               _q(os.path.join(data["user"], "my-bug.md"))))
    return data, text


def cmd_task_lint(ctx, args):
    if bool(args.slugs) == bool(args.all_open):
        raise ValueError("pass task slugs or --all-open (not both)")
    if args.all_open:
        ctx.require_project()
        tasks = [t for t in db.list_tasks(ctx.conn, ctx.project)
                 if t["status"] != "done"]
    else:
        tasks = [cli._get_task(ctx, s) for s in args.slugs]
    rows, needs = [], set()
    for t in tasks:
        parent = (db.get_task(ctx.conn, t["project"], t["parent"])
                  if t.get("parent") else None)
        brief = task_templates.lint(t["detail"],
                                    parent["detail"] if parent else None)
        spike = kb_spike.lint(t)
        needs.update(["brief"] if brief else [])
        needs.update(["spike"] if spike else [])
        sug = None if t.get("size") else routing.suggest_size(t)
        rows.append({"slug": t["slug"], "title": t["title"],
                     "status": t["status"], "problems": brief + spike,
                     "suggested_size": sug and {"size": sug["size"],
                                                "why": sug["why"]}})
    bad = [r for r in rows if r["problems"]]
    # The size suggestions come before the closing summary line, which
    # stays last.
    sizes = ["%s: no size (suggested %s from %s; a suggestion only, set it "
             "with pm task update %s --size %s)" % (
                 r["slug"], r["suggested_size"]["size"],
                 r["suggested_size"]["why"], r["slug"],
                 r["suggested_size"]["size"])
             for r in rows if r["suggested_size"]]
    if bad:
        ctx.exit_code = 1
        lines = ["%s: %s" % (r["slug"], "; ".join(r["problems"]))
                 for r in bad] + sizes
        what = [w for k, w in (
            ("brief", "a done definition or blanks filled in"),
            ("spike", "a 'Deliverable: path/to/doc.md' line")) if k in needs]
        lines.append("%d of %d task%s need%s %s (pm task update SLUG "
                     "--detail ...)" % (
                         len(bad), len(rows), "" if len(rows) == 1 else "s",
                         "s" if len(bad) == 1 else "", " or ".join(what)))
    else:
        lines = sizes + ["%d task%s OK: each has a done definition and no "
                         "unfilled blanks" % (len(rows), "" if len(rows) == 1
                                              else "s")]
    text = "\n".join(lines)
    return {"ok": not bad, "tasks": rows}, text


def register(subparsers):
    p = cli.add_command(subparsers, "template", None,
                        "task templates (pm task add --template NAME)")
    sub = p.add_subparsers(dest="template_cmd", metavar="COMMAND",
                           required=True)
    cli.add_command(sub, "list", cmd_template_list,
                    "list the templates: name, where it comes from, what "
                    "it is for")
    s = cli.add_command(sub, "show", cmd_template_show,
                        "print a template's defaults and skeleton")
    s.add_argument("name")
    cli.add_command(sub, "path", cmd_template_path,
                    "where to put your own templates")

    tsub = cli.subcommands(subparsers, "task")
    lint = cli.add_command(tsub, "lint", cmd_task_lint,
                           "check tasks have a done definition and no "
                           "unfilled template blanks (exit 1 if not)")
    lint.add_argument("slugs", nargs="*", metavar="SLUG")
    lint.add_argument("--all-open", dest="all_open", action="store_true",
                      help="every task that isn't done")
