"""Fixed stateless MCP source adapter over direct IPv4 loopback HTTP."""
import http.client
import io
import socket

from pmtool.source_readers import (
    DeadlineSocketFile, SourceError, WIRE, decode, encode, identifier,
    instant, integer, iso, matches, pack, remaining, utf8,
)

PROTOCOL = "2025-11-25"


def _object(**properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


STRING = {"type": "string"}
TIME = {"type": "string", "format": "date-time"}
TOOLS = [
    {"name": "source_check", "inputSchema": _object(),
     "outputSchema": _object(kind={"enum": ["mail", "notes", "calendar"]},
                             scope_id=STRING, ready={"type": "boolean"})},
    {"name": "source_collect",
     "inputSchema": _object(start=TIME, end=TIME, title_filter={"enum": [None, "stand-up"]},
                            limit={"type": "integer", "minimum": 1, "maximum": 5}),
     "outputSchema": _object(scope_id=STRING,
                             records={"type": "array", "maxItems": 5, "items": _object(
                                 locator=STRING, title=STRING, at=TIME, text=STRING)},
                             omitted={"type": "integer", "minimum": 0})},
]


class _Connection(http.client.HTTPConnection):
    def __init__(self, port, deadline):
        super().__init__("127.0.0.1", port)
        self.deadline = deadline

    def connect(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(remaining(self.deadline))
        self.sock.connect((self.host, self.port))

    def makefile(self, mode):
        return io.BufferedReader(DeadlineSocketFile(self.sock, self.deadline, WIRE))


def _json_equal(actual, expected):
    """Compare typed JSON, including the distinction between bool and int."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            _json_equal(actual[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _json_equal(a, b) for a, b in zip(actual, expected))
    return actual == expected


class _Adapter:
    def __init__(self, config, deadline):
        self.config = config
        self.deadline = deadline
        self.request_id = 0

    def send(self, method, params, *, notification=False):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            self.request_id += 1
            message["id"] = self.request_id
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "Connection": "close"}
        if method != "initialize":
            headers["MCP-Protocol-Version"] = PROTOCOL
        try:
            connection = _Connection(self.config["port"], self.deadline)
            try:
                connection.request("POST", "/mcp", body=encode(message), headers=headers)
                with http.client.HTTPResponse(connection, method="POST") as response:
                    response.begin()
                    if (response.getheader("Mcp-Session-Id") is not None
                            or response.getheader("Content-Encoding") is not None
                            or len(response.headers.get_all("Content-Length", [])) > 1
                            or len(response.headers.get_all("Transfer-Encoding", [])) > 1
                            or (response.chunked and response.getheader("Content-Length") is not None)):
                        raise SourceError()
                    if notification:
                        if (response.status != 202 or response.chunked
                                or response.length not in (0, None)):
                            raise SourceError()
                        # The notification response must end without a body.
                        if response.length is None and response.fp.read(1):
                            raise SourceError()
                        return None
                    media_type = response.getheader("Content-Type", "").split(";")[0].strip().lower()
                    if response.status != 200 or media_type != "application/json":
                        raise SourceError()
                    if response.length is not None and response.length > WIRE:
                        raise SourceError()
                    if response.length is None and not response.chunked:
                        raise SourceError()
                    length = response.length
                    raw = response.read(WIRE + 1)
                    if len(raw) > WIRE or (length is not None and len(raw) != length):
                        raise SourceError()
                    message = decode(raw)
            finally:
                connection.close()
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if isinstance(exc, SourceError):
                raise
            raise SourceError() from None
        if (not isinstance(message, dict) or set(message) != {"jsonrpc", "id", "result"}
                or message["jsonrpc"] != "2.0"
                or not _json_equal(message["id"], self.request_id)
                or not isinstance(message["result"], dict)):
            raise SourceError()
        return message["result"]

    def call(self, name, args):
        result = self.send("tools/call", {"name": name, "arguments": args})
        if (set(result) - {"structuredContent", "content", "isError"}
                or not isinstance(result.get("structuredContent"), dict)
                or result.get("isError", False) is not False):
            raise SourceError()
        structured = result["structuredContent"]
        content = result.get("content", [])
        if content != []:
            if (not isinstance(content, list) or len(content) != 1
                    or not isinstance(content[0], dict) or set(content[0]) != {"type", "text"}
                    or content[0]["type"] != "text" or not utf8(content[0]["text"], 1, WIRE)
                    or not _json_equal(decode(content[0]["text"].encode("utf-8")), structured)):
                raise SourceError()
        if structured.get("scope_id") != self.config["scope_id"]:
            raise SourceError()
        return structured

    def verify(self):
        init = self.send("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                       "clientInfo": {"name": "SkillPM", "version": "1"}})
        info = {"name": self.config["server"], "version": self.config["version"]}
        if (set(init) != {"protocolVersion", "capabilities", "serverInfo"}
                or init["protocolVersion"] != PROTOCOL or init["serverInfo"] != info
                or not any(_json_equal(init["capabilities"], {"tools": caps})
                           for caps in ({}, {"listChanged": False}))):
            raise SourceError()
        self.send("notifications/initialized", {}, notification=True)
        listing = self.send("tools/list", {})
        definitions = listing.get("tools")
        if (set(listing) != {"tools"} or not isinstance(definitions, list)
                or len(definitions) != len(TOOLS) or any(not isinstance(d, dict) for d in definitions)
                or not all(any(_json_equal(d, pinned) for d in definitions) for pinned in TOOLS)):
            raise SourceError()
        result = self.call("source_check", {})
        if set(result) != {"kind", "scope_id", "ready"} or result["kind"] != self.config["kind"]:
            raise SourceError()
        if result["ready"] is False:
            raise SourceError(state="needs_access")
        if result["ready"] is not True:
            raise SourceError()


def check(_kind, config, deadline, **_):
    _Adapter(config, deadline).verify()
    return config


def collect(_kind, config, start, end, title_filter, limit, deadline, **_):
    adapter = _Adapter(config, deadline)
    adapter.verify()
    batch = adapter.call("source_collect", {"start": iso(start), "end": iso(end),
                                            "title_filter": title_filter, "limit": limit})
    if (set(batch) != {"scope_id", "records", "omitted"}
            or not isinstance(batch["records"], list) or len(batch["records"]) > limit
            or not integer(batch["omitted"], 0, 2**53 - 1)):
        raise SourceError()
    records, seen = [], set()
    for row in batch["records"]:
        if (not isinstance(row, dict) or set(row) != {"locator", "title", "at", "text"}
                or not identifier(row["locator"], 256) or row["locator"] in seen
                or not utf8(row["title"], 0, WIRE) or not utf8(row["text"], 0, WIRE)
                or not matches(row["title"], title_filter)):
            raise SourceError()
        at = instant(row["at"])
        if not start <= at < end:
            raise SourceError()
        seen.add(row["locator"])
        records.append(dict(row, at=at))
    # The sidecar contract has a count but no complete-coverage flag.
    return pack(records, batch["omitted"], bool(batch["omitted"]), limit, title_filter)
