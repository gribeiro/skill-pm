"""``pm lan``: the passcode and sessions of the board's network access
(``pm serve --lan``; docs/lan.md).

``pm lan passcode`` reads the passcode from a hidden prompt (asked twice)
or one line of stdin (``--stdin``), never from the command line;
``--generate`` makes one and prints it once. Setting and clearing it
refuse agents (``plugin_trust.agent_problem``, as ``pm plugin add``);
closing access (``off``, ``logout-all``) is anyone's. Standard library
only."""

import getpass
import os
import signal
import sys
import time
import urllib.parse

from pmtool import cli, db
from pmtool.cli import PMError


def _refuse_agents():
    from pmtool import lan_serve
    why = lan_serve.refusal()
    if why:
        raise PMError(why.replace("open the board to your network",
                                  "set the board's network passcode"))


def _read_passcode(args):
    from pmtool import lan_passcode
    if args.stdin:
        line = sys.stdin.readline()
        code = line[:-1] if line.endswith("\n") else line
        code = code[:-1] if code.endswith("\r") else code
    else:
        if not (sys.stdin.isatty()):
            raise PMError("no terminal to ask the passcode in: pipe it with "
                          "--stdin, or use --generate")
        code = getpass.getpass("New board passcode: ")
        if getpass.getpass("Again: ") != code:
            raise PMError("the two passcodes differ; nothing was changed")
    why = lan_passcode.check_text(code)
    if why:
        raise PMError(why + "; nothing was changed")
    return code


def cmd_passcode(ctx, args):
    from pmtool import lan_passcode, lan_sessions
    _refuse_agents()
    if args.generate and args.stdin:
        raise PMError("--generate and --stdin don't go together")
    code = lan_passcode.generate() if args.generate else _read_passcode(args)
    rec = lan_passcode.store(code, db.now())
    ended = lan_sessions.Store(lan_sessions.path()).end_all()
    where = lan_passcode.path()
    data = {"set": True, "at": rec["set"], "file": where, "kdf": rec["kdf"],
            "sessions_ended": ended}
    lines = []
    if args.generate:
        data["passcode"] = code
        lines.append("Passcode: %s" % code)
        lines.append("It is shown only this once. Type it on each device "
                     "that opens the board over the network.")
    lines.append("pm: passcode set; only a salted %s hash is kept, in %s"
                 % (rec["kdf"], where))
    if ended:
        lines.append("pm: %d device%s logged in before must log in again"
                     % (ended, "" if ended == 1 else "s"))
    lines.append("pm: open the board to your network with `pm serve --ensure "
                 "--lan`")
    return data, "\n".join(lines)


def cmd_clear(ctx, args):
    from pmtool import lan_passcode, lan_sessions
    _refuse_agents()
    had = lan_passcode.clear()
    ended = lan_sessions.Store(lan_sessions.path()).end_all()
    return ({"cleared": had, "sessions_ended": ended},
            "pm: %s; %d session%s ended. A board on the network now refuses "
            "every login." % ("passcode removed" if had else
                              "no passcode was set", ended,
                              "" if ended == 1 else "s"))


def _boards():
    """``[(pid, port, host, lan or None)]`` of the board servers on this home."""
    from pmtool import lan_serve, paths, serve_presence
    out = []
    for rec in serve_presence.running(paths.state_dir()):
        port = rec.get("port")
        host = urllib.parse.urlsplit(rec.get("url") or "").hostname
        if isinstance(port, int) and host:
            out.append((rec.get("pid"), port, host,
                        lan_serve.probe(host, port)))
    return out


def _recent(ctx):
    """The newest agent actions of network devices (``lan_action``), or
    None when the database can't be read."""
    from pmtool import lan_rules
    try:
        if not os.path.exists(str(db.db_path())):
            return []   # never create the database to say nothing
        return lan_rules.recent(ctx.conn, RECENT)
    except Exception:  # noqa: BLE001 - the rest of the status still shows
        return None


RECENT = 10


def cmd_status(ctx, args):
    from pmtool import lan_passcode, lan_rules, lan_sessions
    rec = lan_passcode.load()
    pc = lan_passcode.record_id(rec)
    live = lan_sessions.Store(lan_sessions.path()).live(pc) if pc else []
    boards = [{"pid": pid, "port": port, "lan": lan}
              for pid, port, _host, lan in _boards()]
    data = {"passcode_set": rec is not None,
            "passcode_at": rec.get("set") if rec else None,
            "sessions": [{"created": _iso(s["created"]),
                          "expires": _iso(s["expires"]),
                          "addr": s.get("addr"), "agent": s.get("agent")}
                         for s in sorted(live, key=lambda s: s["created"])],
            "boards": boards, "can": lan_rules.DEVICE_CAN,
            "agent_actions": _recent(ctx)}
    lines = ["Passcode: %s" % ("set %s" % (rec.get("set") or "")
                               if rec else "not set (`pm lan passcode`)")]
    on = [b for b in boards if b["lan"]]
    if on:
        for b in on:
            lines.append("Reachable from your network at %s (pid %s)"
                         % (b["lan"]["url"], b["pid"]))
    else:
        lines.append("Not reachable from your network (start with `pm serve "
                     "--ensure --lan`)")
    lines.append("Devices logged in: %d" % len(live))
    for s in data["sessions"]:
        lines.append("  %s since %s, until %s%s" % (
            s["addr"] or "?", s["created"], s["expires"],
            (" (%s)" % s["agent"][:60]) if s["agent"] else ""))
    lines.append(lan_rules.DEVICE_CAN)
    acts = data["agent_actions"]
    if acts:
        lines.append("Agents started or stopped from a device on your "
                     "network (newest first):")
        for a in acts:
            lines.append("  %s  %s: %s" % (a["time"], a["project"] or "-",
                                           a["text"]))
    elif acts is not None:
        lines.append("No agent was started or stopped from a device on your "
                     "network.")
    return data, "\n".join(lines)


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def cmd_logout_all(ctx, args):
    from pmtool import lan_sessions
    n = lan_sessions.Store(lan_sessions.path()).end_all()
    return {"ended": n}, ("pm: %d session%s ended; every device must log in "
                          "again" % (n, "" if n == 1 else "s"))


def cmd_off(ctx, args):
    from pmtool import lan_serve, server
    closed = []
    for pid, port, host, lan in _boards():
        if not lan:
            continue
        check = server._serve_check(pid)
        if check is None:
            # Never say "no board is reachable" about one not checked.
            raise PMError((server.BUSY_PS_TEXT % (pid, "closed")) +
                          "; the board may still be reachable from your "
                          "network")
        if not check:
            continue
        os.kill(pid, signal.SIGUSR2)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if not lan_serve.probe(host, port):
                break
            time.sleep(0.1)
        else:
            raise PMError("the board (pid %d) did not close its network "
                          "listener; stop it with `pm serve --stop`" % pid)
        closed.append({"pid": pid, "url": lan["url"]})
    if not closed:
        return ({"closed": []},
                "pm: no board is reachable from your network")
    return ({"closed": closed},
            "\n".join("pm: closed network access at %s (pid %d); the board "
                      "stays on this computer" % (c["url"], c["pid"])
                      for c in closed))


def register(subparsers):
    p = cli.add_command(subparsers, "lan", None,
                        "the board's network access (pm serve --lan): its "
                        "passcode and logged-in devices")
    sub = p.add_subparsers(dest="lan_command", metavar="COMMAND",
                           required=True)
    pc = cli.add_command(sub, "passcode", cmd_passcode,
                         "set the passcode devices on your network log in "
                         "with (hidden prompt; never on the command line)")
    pc.add_argument("--generate", action="store_true",
                    help="make a random passcode and print it once")
    pc.add_argument("--stdin", action="store_true",
                    help="read the passcode from one line of stdin")
    cli.add_command(sub, "status", cmd_status,
                    "whether a passcode is set, the devices logged in and "
                    "where the board is reachable from your network")
    cli.add_command(sub, "logout-all", cmd_logout_all,
                    "end every device's session")
    cli.add_command(sub, "off", cmd_off,
                    "close the running board's network listener; the board "
                    "stays on this computer")
    cli.add_command(sub, "clear", cmd_clear,
                    "remove the passcode and end every session")
