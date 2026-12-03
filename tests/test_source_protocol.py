"""Synthetic protocol, sample, and CLI output contract fixtures."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from pmtool import cli, source_checks, source_protocol, source_records as wire

AT = "2026-12-02T14:00:00Z"
SINCE = "2026-12-01T00:00:00Z"
UNTIL = "2026-12-04T00:00:00Z"
ITEM = {"name": "alpha", "at": AT, "body": "Synthetic text.", "ignored": 7}
RECORD = {"from": "alpha", "title": "alpha", "at": AT, "text": "Synthetic text."}
MANIFEST = {"name": "fixture", "content": "other", "reaches": [], "secrets": []}
MARKDOWN = """# Fixture protocol

## Input
Synthetic records in a test fixture.

## How it is reached
Read from the fixture.

## One item
```json
%s
```

## Records
Use name for both id and title, use at for time, and body for text. Omit ignored.
```json
%s
```

## Selection
Choose the inclusive start and exclusive end, then limit.

## Never
Write or open other inputs.

## Secrets
```json
%s
```

## Failures
```json
{"read_failed":"The fixture could not be read."}
```
"""


def markdown(secrets=(), item=ITEM, record=RECORD):
    return MARKDOWN % (
        json.dumps({"fields": {"name": "string", "at": "string", "body": "string",
                               "ignored": "integer"},
                    "sample": [item], "order": ["at", "name"]}),
        json.dumps({"map": {"from": ["name"], "title": ["name"], "at": ["at"],
                            "text": ["body"]},
                    "sample": [record], "left_out": ["ignored"]}),
        json.dumps(list(secrets)),
    )


INGEST = '''
import json
import sys

request = json.load(sys.stdin)
if sys.argv[1] == "fetch":
    print(json.dumps({"items": [ITEM]}))
else:
    print(json.dumps({"records": [{"from": item["name"], "title": item["name"],
                                   "at": item["at"], "text": item["body"]}
                                  for item in request["items"]]}))
'''


def write_version(folder, *, code=INGEST, manifest=None, protocol=None):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = MANIFEST if manifest is None else manifest
    (folder / "ingest.py").write_text("ITEM = %r\n" % ITEM + code, encoding="utf-8")
    (folder / "source.json").write_bytes(wire.encode(manifest))
    (folder / "protocol.md").write_text(markdown(manifest["secrets"]) if protocol is None else protocol,
                                       encoding="utf-8")
    return source_protocol.load_version(folder, name=manifest["name"])


class SourceProtocolCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "version"

    def test_ordered_sections_and_examples(self):
        version = write_version(self.folder)
        self.assertEqual(version.protocol.order, ("at", "name"))
        self.assertEqual(version.protocol.left_out, ("ignored",))
        self.assertEqual(version.protocol.sample_items, [ITEM])
        self.assertEqual(version.protocol.sample_records, [RECORD])
        self.assertEqual(source_checks.check_sample(version, pm_home=self.root),
                         {"conforms": True, "sample_identical": True})

    def test_rejects_missing_or_repeated_heading_block_and_mismatched_secret(self):
        sample = markdown()
        invalid = (
            sample.replace("## Never", "# Never"),
            sample.replace("## Selection", "## Never"),
            sample.replace("## Never\nWrite or open other inputs.", "## Never\n"),
            sample.replace("[]\n```", "[]\n```\n```json\n[]\n```"),
            sample.replace("[]\n```", '["password"]\n```'),
            sample.replace('"left_out": ["ignored"]', '"left_out": ["ignored", "name"]'),
            sample.replace('"left_out": ["ignored"]', '"left_out": []'),
            sample.replace('"ignored": 7', '"ignored": true'),
            sample.replace('"from": "alpha"', '"from": ""'),
            sample.replace('"order": ["at", "name"]', '"order": ["absent"]'),
            sample.replace('"name": "alpha"', '"name": "alpha", "name": "twice"'),
        )
        for protocol in invalid:
            with self.subTest(protocol=invalid.index(protocol)), self.assertRaises(wire.SourceError):
                source_protocol.parse(protocol, MANIFEST)

    def test_version_files_are_bounded_regular_utf8_and_exact(self):
        write_version(self.folder)
        for raw in (bytes([255]), b"#" * source_protocol.MAX_VERSION_BYTES):
            with self.subTest(size=len(raw)), self.assertRaises(wire.SourceError):
                (self.folder / "ingest.py").write_bytes(raw)
                source_protocol.load_version(self.folder)
        write_version(self.folder)
        extra = self.folder / "extra"
        extra.touch()
        with self.assertRaises(wire.SourceError):
            source_protocol.load_version(self.folder)
        extra.unlink()
        program = self.folder / "ingest.py"
        program.rename(self.root / "actual.py")
        program.symlink_to(self.root / "actual.py")
        with self.assertRaises(wire.SourceError):
            source_protocol.load_version(self.folder)

    def test_manifest_shape_and_bounds(self):
        for change in ({"name": "../bad"}, {"content": "contacts"}, {"extra": "value"},
                       {"reaches": ["é" * 61]}, {"reaches": list("123456789")},
                       {"secrets": ["bad-key"]}, {"secrets": ["key", "key"]}):
            with self.subTest(change=change), self.assertRaisesRegex(wire.SourceError, "bad_protocol"):
                source_protocol.parse_manifest(wire.encode(dict(MANIFEST, **change)))
        with self.assertRaises(wire.SourceError):
            source_protocol.parse_manifest(wire.encode(MANIFEST), name="other")

    def test_conformance_and_excluded_fields(self):
        version = write_version(self.folder, code=INGEST.replace('item["body"]', '"Wrong"'))
        with self.assertRaisesRegex(wire.SourceError, "^not_conforming$") as mismatch:
            source_checks.check_sample(version, pm_home=self.root)
        self.assertEqual(mismatch.exception.locator, "alpha")
        conditional = 'item["body"] if item["ignored"] == 7 else "Wrong"'
        version = write_version(self.folder, code=INGEST.replace('item["body"]', conditional))
        with self.assertRaisesRegex(wire.SourceError, "^uses_left_out_field ignored$"):
            source_checks.check_sample(version, pm_home=self.root)

    def test_check_output_cli_returns_counts_and_does_not_run_program(self):
        write_version(self.folder, code="raise RuntimeError('should never execute')")
        fixture = self.root / "out.json"
        for rows, code, expected in (([ITEM], 0, {"items": 1}),
                                     ([dict(ITEM, body=7)], 2, {"error": "bad_item"})):
            fixture.write_bytes(wire.encode({"items": rows}))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                result = cli.main(["--json", "source", "check-output", "--from", str(self.folder),
                                   "--mode", "fetch", "--file", str(fixture)])
            self.assertEqual(result, code, err.getvalue())
            self.assertEqual(json.loads(out.getvalue()), expected)
            self.assertNotIn(ITEM["body"], out.getvalue() + err.getvalue())
