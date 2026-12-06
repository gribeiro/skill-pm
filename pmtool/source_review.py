"""List source code for review without importing or executing the ingest."""

import ast
import re

from pmtool.source_protocol import reach_kind

LISTING_NOTE = "This list helps you read the code. It cannot prove what the code does."
PROTOCOL_NOTE = ("pm checked the sample and the item fields. It cannot check that the program "
                 "reads only this place, read-only, or that the fields hold what their names say.")

NONDETERMINISTIC = frozenset(("random", "secrets", "uuid", "time", "threading",
                              "concurrent", "locale"))
NETWORK = frozenset(("socket", "ssl", "http", "urllib", "imaplib", "smtplib"))
DYNAMIC = frozenset(("eval", "exec", "compile", "__import__"))
START = frozenset(("system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp"))
WRITES = frozenset(("write", "writelines", "write_text", "write_bytes", "rename", "replace",
                    "unlink", "remove", "rmdir", "rmtree", "mkdir", "makedirs", "touch",
                    "chmod", "chown", "symlink", "link", "copyfile", "copytree", "move",
                    "truncate"))
MAIL_CHANGES = frozenset(("store", "expunge", "move", "copy", "uid_store", "uid_expunge",
                          "uid_move", "uid_copy"))
HOST_LITERAL = re.compile(r"^(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?::[0-9]+)?$")


def _name(node, aliases):
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = _name(node.value, aliases)
        return base + "." + node.attr if base else node.attr
    return ""


def _imports(node):
    if isinstance(node, ast.Import):
        return [(item.asname or item.name.split(".")[0], item.name) for item in node.names]
    if isinstance(node, ast.ImportFrom):
        prefix = node.module or ""
        return [(item.asname or item.name, prefix + "." + item.name) for item in node.names]
    return []


def _constant(node):
    return node.value if isinstance(node, ast.Constant) else None


def _keyword(call, name, fallback=None):
    return next((arg.value for arg in call.keywords if arg.arg == name), fallback)


def _mail_change(call, tail):
    if tail == "select":
        readonly = _keyword(call, "readonly", call.args[1] if len(call.args) > 1 else None)
        return _constant(readonly) is not True
    if tail == "uid" and call.args:
        command = _constant(call.args[0])
        return not isinstance(command, str) or command.lower() in MAIL_CHANGES
    return tail in MAIL_CHANGES


def _open_writes(call, name):
    if name == "os.open":
        flags = _keyword(call, "flags", call.args[1] if len(call.args) > 1 else None)
        return _constant(flags) != 0 and _name(flags, {}) != "os.O_RDONLY"
    mode_index = 1 if name in ("open", "io.open", "builtins.open") else 0
    mode = _keyword(call, "mode", call.args[mode_index] if len(call.args) > mode_index
                    else ast.Constant("r"))
    value = _constant(mode)
    return not isinstance(value, str) or any(char in value for char in "wax+")


def _env_access(node, parent):
    if isinstance(parent, ast.Subscript) and parent.value is node:
        return _constant(parent.slice)
    if isinstance(parent, ast.Attribute) and parent.attr == "get":
        return None  # the call handles the key
    return False


def _call_flags(node, name, parents, aliases):
    root, tail = name.split(".")[0], name.split(".")[-1]
    if tail in DYNAMIC:
        yield "hard", "dynamic code execution"
    if tail in ("hash", "id", "now", "utcnow", "today") or root in NONDETERMINISTIC:
        yield "hard", "can make the ingest nondeterministic"
    if name in ("os.getenv", "os.environ.get") and (
            not node.args or _constant(node.args[0]) not in ("HOME", "TMPDIR")):
        yield "hard", "reads an undeclared environment variable"
    if tail in ("listdir", "scandir", "glob", "iglob", "rglob", "iterdir"):
        parent = parents.get(node)
        if not isinstance(parent, ast.Call) or _name(parent.func, aliases) not in (
                "sorted", "builtins.sorted"):
            yield "hard", "reads directory entries outside sorted()"
    if root not in ("os", "shutil", "pathlib") and _mail_change(node, tail):
        yield "hard", "Can change mail"
    if root == "subprocess" or tail in START or tail.startswith(("execv", "spawnv")):
        yield "ack", "runs a program"
    if (tail in WRITES and not (tail == "replace" and len(node.args) >= 2 and root != "os")
            or tail == "open" and _open_writes(node, name)):
        yield "ack", "can write, move or delete a file"
    if root in NETWORK or tail in ("connect", "send", "sendall", "sendto", "sendmail",
                                   "send_message", "urlopen", "request"):
        yield "list", "can connect or send data"
    if tail == "open" and not _open_writes(node, name):
        yield "list", "opens a file"


def listing(code, protocol, reaches):
    """Items are {n,line,level,flag,detail}; only 'ack' requires an acknowledgement."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return [{"n": 1, "line": 1, "level": "hard", "flag": "invalid Python", "detail": ""}]
    nodes = list(ast.walk(tree))
    parents = {child: parent for parent in nodes for child in ast.iter_child_nodes(parent)}
    aliases = dict(pair for node in nodes for pair in _imports(node))
    input_match = re.search(r"(?ms)^## Input\s*\n(.*?)(?=^## |\Z)", protocol)
    input_text = input_match[1] if input_match else ""
    kinds = {reach_kind(entry) for entry in reaches}
    findings = set()
    for node in nodes:
        line = getattr(node, "lineno", 0)
        for _, module in _imports(node):
            findings.add((line, "list", "imports", module))
            root = module.split(".")[0]
            if root in NONDETERMINISTIC:
                findings.add((line, "hard", "can make the ingest nondeterministic", module))
            if "host" not in kinds and root in NETWORK:
                findings.add((line, "hard", "uses network with no declared host:port", module))
            if "program" not in kinds and root == "subprocess":
                findings.add((line, "hard", "uses a program with no declared program path", module))
        if isinstance(node, ast.Call):
            name = _name(node.func, aliases)
            flags = list(_call_flags(node, name, parents, aliases))
            for level, flag in flags:
                findings.add((line, level, flag, name))
            if "host" not in kinds and ("list", "can connect or send data") in flags:
                findings.add((line, "hard", "uses network with no declared host:port", name))
            if "program" not in kinds and ("ack", "runs a program") in flags:
                findings.add((line, "hard", "uses a program with no declared program path", name))
        if isinstance(node, (ast.Name, ast.Attribute)) and _name(node, aliases) == "os.environ":
            key = _env_access(node, parents.get(node))
            if key is not None and key not in ("HOME", "TMPDIR"):
                findings.add((line, "hard", "reads an undeclared environment variable", "os.environ"))
            if isinstance(parents.get(node), ast.Subscript) and key not in ("HOME", "TMPDIR"):
                findings.add((line, "hard", "reads an undeclared environment variable", "os.environ"))
        value = _constant(node)
        if isinstance(value, str):
            if value.startswith(("/", "~/", "../", "./")):
                level = "list" if value in input_text else "ack"
                findings.add((line, level, "path literal", value[:240]))
            elif "://" in value or HOST_LITERAL.fullmatch(value):
                findings.add((line, "list", "host or URL literal", value[:240]))
    return [dict(n=index, line=line, level=level, flag=flag, detail=detail)
            for index, (line, level, flag, detail) in enumerate(sorted(findings), 1)]
