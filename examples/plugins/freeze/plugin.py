"""pm plugin `freeze`: `pm freeze on|off|status`; merges are refused while on."""

from pmtool.plugins import Veto


def setup(api):
    def cmd_freeze(ctx, args):
        ctx.require_project()
        if args.state in ("on", "off"):
            api.set_setting(ctx.conn, "frozen", args.state == "on",
                            project=ctx.project)
            api.set_setting(ctx.conn, "reason",
                            args.reason if args.state == "on" else None,
                            project=ctx.project)
        s = api.settings(ctx.conn, ctx.project)
        text = "%s is %s" % (ctx.project,
                             "frozen" if s["frozen"] else "not frozen")
        if s["frozen"] and s["reason"]:
            text += ": " + s["reason"]
        return ({"project": ctx.project, "frozen": s["frozen"],
                 "reason": s["reason"]}, text)

    def configure(p):
        p.add_argument("state", nargs="?", default="status",
                       choices=("on", "off", "status"))
        p.add_argument("--reason", default="",
                       help="why (shown when a merge is refused)")

    def refuse_when_frozen(hctx, req):
        s = api.settings(hctx.conn, req["project"])
        if s["frozen"]:
            return Veto("%s is frozen%s; run `pm freeze off` to thaw"
                        % (req["project"],
                           " (%s)" % s["reason"] if s["reason"] else ""))
        return None

    def note_merge(hctx, event):
        api.log("merged %s into %s" % (event["data"].get("branch"),
                                       event["data"].get("base")))

    api.command("freeze", cmd_freeze, "freeze or thaw merges in a project",
                configure=configure)
    api.before_merge(refuse_when_frozen, timeout=2.0)
    api.on_event("merge", note_merge)
