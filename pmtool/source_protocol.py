"""The manifest and eight-section Markdown protocol for a generic source."""
from dataclasses import dataclass
from ipaddress import IPv6Address
import os
from pathlib import Path
import re
import stat

from pmtool import source_records as wire

MAX_VERSION_BYTES = 64 * 1024
FILES = ("protocol.md", "source.json", "ingest.py")
CONTENT = ("mail", "notes", "calendar", "other")
NAME = re.compile(r"[a-z][a-z0-9-]{0,39}")
KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
HOST_PORT = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\]):([0-9]{1,5})")
APP = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]*")
HEADINGS = ("Input", "How it is reached", "One item", "Records", "Selection",
            "Never", "Secrets", "Failures")
JSON_SECTIONS = {"One item", "Records", "Secrets", "Failures"}
HEADING = re.compile(r" {0,3}##(?:[ \t]+(.*)|[ \t]*)")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*(.*)")


@dataclass(frozen=True)
class Protocol:
    fields: dict
    order: tuple
    sample_items: list
    mapping: dict
    left_out: tuple
    sample_records: list
    secrets: tuple
    failures: dict


@dataclass(frozen=True)
class Version:
    folder: Path
    manifest: dict
    protocol: Protocol
    files: dict


def _invalid(section):
    return wire.SourceError("bad_protocol", field=section)


def _names(values, validator, *, minimum=0, maximum=None):
    return (isinstance(values, list) and len(values) >= minimum
            and (maximum is None or len(values) <= maximum)
            and all(isinstance(value, str) and validator(value) for value in values)
            and len(set(values)) == len(values))


def reach_kind(value):
    """Classify a declaration without probing a host, app or path."""
    if value.startswith("program:/") and len(value) > len("program:/"):
        return "program"
    if value.startswith(("/", "~/", "./", "../")):
        return "file"
    address = HOST_PORT.fullmatch(value)
    if address and 1 <= int(address[2]) <= 65535:
        host = address[1]
        if host.startswith("["):
            try:
                IPv6Address(host[1:-1])
            except ValueError:
                return None
        return "host"
    if APP.fullmatch(value):
        return "app"
    return None


def parse_manifest(raw, *, name=None):
    try:
        manifest = wire.shape(wire.decode(raw), ("name", "content", "reaches", "secrets"))
    except wire.SourceError:
        raise _invalid("source.json") from None
    actual = manifest["name"]
    if (not isinstance(actual, str) or not NAME.fullmatch(actual)
            or (name is not None and name != actual) or manifest["content"] not in CONTENT
            or not _names(manifest["reaches"],
                          lambda value: wire.identifier(value, 120) and reach_kind(value), maximum=8)
            or not _names(manifest["secrets"], KEY.fullmatch, maximum=4)):
        raise _invalid("source.json")
    return manifest


def _blocks(markdown):
    """Recognize sections and JSON fences without interpreting fenced headings."""
    sections = {}
    blocks = {}
    section = None
    fence = None
    capture = None
    for line in markdown.split("\n"):
        marker = FENCE.fullmatch(line)
        if fence is not None:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                if capture is not None:
                    try:
                        blocks[section] = wire.decode("\n".join(capture).encode("utf-8"))
                    except wire.SourceError:
                        raise _invalid(section) from None
                fence = capture = None
            elif capture is not None:
                capture.append(line)
            continue
        heading = HEADING.fullmatch(line)
        if heading:
            title = (heading[1] or "").strip()
            if len(sections) == len(HEADINGS) or title != HEADINGS[len(sections)]:
                raise _invalid("headings")
            section = title
            sections[section] = []
        elif marker:
            fence = marker[1]
            if marker[2].strip() == "json":
                if section not in JSON_SECTIONS or section in blocks:
                    raise _invalid(section or "headings")
                capture = []
        elif section and line.strip():
            sections[section].append(line)
    if fence is not None or tuple(sections) != HEADINGS or blocks.keys() != JSON_SECTIONS:
        raise _invalid("headings")
    for section in HEADINGS:
        if (section not in blocks or section == "Records") and not sections[section]:
            raise _invalid(section)
    return blocks


def parse(markdown, manifest):
    """Check structure and validate the synthetic examples without running code."""
    if not wire.utf8(markdown, 1, MAX_VERSION_BYTES):
        raise _invalid("protocol.md")
    blocks = _blocks(markdown.replace("\r\n", "\n"))

    try:
        item = wire.shape(blocks["One item"], ("fields", "order", "sample"))
    except wire.SourceError:
        raise _invalid("One item") from None
    fields = item["fields"]
    if (not isinstance(fields, dict) or not 1 <= len(fields) <= 16
            or not all(wire.identifier(key, MAX_VERSION_BYTES) and kind in ("string", "integer")
                       for key, kind in fields.items())
            or not _names(item["order"], fields.__contains__, minimum=1)):
        raise _invalid("One item")

    try:
        records = wire.shape(blocks["Records"], ("map", "left_out", "sample"))
        mapping = wire.shape(records["map"], wire.RECORD_FIELDS)
    except wire.SourceError:
        raise _invalid("Records") from None
    left_out = records["left_out"]
    if (not _names(left_out, fields.__contains__)
            or not all(_names(uses, fields.__contains__) for uses in mapping.values())):
        raise _invalid("Records")
    uses = {field for dependencies in mapping.values() for field in dependencies}
    if uses.intersection(left_out) or uses.union(left_out) != fields.keys():
        raise _invalid("Records")

    secrets = blocks["Secrets"]
    if secrets != manifest["secrets"]:
        raise _invalid("Secrets")
    failures = blocks["Failures"]
    if (not isinstance(failures, dict) or len(failures) > 12
            or not all(KEY.fullmatch(reason) and reason not in wire.FIXED_REASONS
                       and wire.identifier(meaning, 200)
                       for reason, meaning in failures.items())):
        raise _invalid("Failures")

    protocol = Protocol(fields, tuple(item["order"]), item["sample"], mapping,
                        tuple(left_out), records["sample"], tuple(secrets), failures)
    if not protocol.sample_items:
        raise _invalid("One item")
    wire.validate_items(protocol.sample_items, protocol, limit=5)
    wire.validate_records(protocol.sample_records)
    return protocol


def load_version(folder, *, name=None, author_folder=False):
    """Read the version files, allowing local test assets in an author's folder."""
    folder = Path(os.path.abspath(folder))
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    files = {}
    budget = MAX_VERSION_BYTES
    try:
        root = os.open(folder, flags | os.O_DIRECTORY)
        try:
            entries = set(os.listdir(root))
            allowed = set(FILES)
            if author_folder:
                if "sample.json" in entries:
                    allowed.add("sample.json")
                if "fixtures" in entries:
                    # Validate the entry without opening or traversing the directory.
                    if not stat.S_ISDIR(os.stat("fixtures", dir_fd=root,
                                                follow_symlinks=False).st_mode):
                        raise _invalid("version files")
                    entries.remove("fixtures")
            if entries != allowed:
                raise _invalid("version files")
            for filename in sorted(allowed):
                fd = os.open(filename, flags, dir_fd=root)
                with os.fdopen(fd, "rb") as file:
                    info = os.fstat(file.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise _invalid("version files")
                    if info.st_size > budget:
                        raise _invalid("version size")
                    data = file.read(budget + 1)
                    if len(data) > budget:
                        raise _invalid("version size")
                    budget -= len(data)
                    files[filename] = data
        finally:
            os.close(root)
        markdown = files["protocol.md"].decode("utf-8")
        files["ingest.py"].decode("utf-8")
    except (OSError, UnicodeError):
        raise _invalid("version files") from None
    manifest = parse_manifest(files["source.json"], name=name)
    protocol = parse(markdown, manifest)
    sample = files.pop("sample.json", None)
    if sample is not None:
        sidecar = wire.shape(wire.decode(sample), ("items",))
        rows = wire.validate_items(sidecar["items"], protocol, limit=5)
        if wire.encode(rows) != wire.encode(protocol.sample_items):
            raise _invalid("sample.json")
    return Version(folder, manifest, protocol, files)
