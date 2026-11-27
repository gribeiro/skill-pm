"""Secrets across every cut a transcript goes through before it leaves pm:
output blocks (100 lines, 4,000 characters, a blank line, a JSON event, a
live-tail time gap), pages, tails and index checkpoints, a cursor pm did
not give out, live reads, the head/tail cut of a long item, a tool call's
summary, JSON strings with escaped newlines, the archive, ``pm run
transcript``, ``pm worker logs`` and ``pm squad logs``.

Each secret is placed across the cut at several offsets; no run of
:data:`N` characters of it may appear in anything returned
(pmtool/transcript_mask.py, pmtool/transcripts.py)."""

import base64
import io
import json
import os
import random
import shutil
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from pmtool import (cli, db, runs_cli, squad_runtime, transcript_mask,
                    transcript_plain, transcripts)
from pmtool.transcript_mask import mask, mask_cut

N = 8          # no run this long of a secret may be returned
CAP = transcripts.RESULT_CAP
BLOCK_LINES = transcript_plain.BLOCK_LINES
BLOCK_CHARS = transcript_plain.BLOCK_CHARS

_rnd = random.Random(20261127)


def b64(n, url=False):
    s = base64.b64encode(bytes(_rnd.getrandbits(8) for _ in range(n))).decode()
    return s.replace("+", "-").replace("/", "_").rstrip("=") if url else s


def pem(kind="RSA PRIVATE KEY", nbytes=1190, headers=(), label=None):
    """``(text, secret)``: a key block and its secret part (the body)."""
    body = b64(nbytes)
    lines = [body[i:i + 64] for i in range(0, len(body), 64)]
    label = label or kind
    head = list(headers) + ([""] if headers else [])
    text = "\n".join(["-----BEGIN %s-----" % label] + head + lines +
                     ["-----END %s-----" % label])
    return text, body


PEMS = {
    "rsa": pem(),
    "pkcs8": pem("PRIVATE KEY", 1210),
    "ec": pem("EC PRIVATE KEY", 120),
    "openssh": pem("OPENSSH PRIVATE KEY", 400),
    "encrypted": pem("ENCRYPTED PRIVATE KEY", 1250),
    # Traditional encrypted PEM: headers, then a blank line.
    "rsa-encrypted": pem(headers=("Proc-Type: 4,ENCRYPTED",
                                  "DEK-Info: AES-128-CBC,0123456789ABCDEF")),
    "pgp": pem(label="PGP PRIVATE KEY BLOCK", nbytes=900,
               headers=("Version: GnuPG v2",)),
}
JWT = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJ" + b64(600, url=True) + \
    "." + b64(256, url=True)
OPAQUE = b64(1400, url=True).replace("-", "x").replace("_", "y")
MODEL_KEY = "mk" + b64(30, url=True).replace("-", "q").replace("_", "z")
# One-line secrets: (text, secret part, keys).
LONG = {
    "bearer": ("Authorization: Bearer " + OPAQUE, OPAQUE, ()),
    "jwt": ("token " + JWT, JWT, ()),
    "model key": ("using " + MODEL_KEY + " now", MODEL_KEY, (MODEL_KEY,)),
    "sk": ("ANTHROPIC_API_KEY=sk-ant-api03-" + "Q7" * 40,
           "sk-ant-api03-" + "Q7" * 40, ()),
    "bare sk": ("use sk-ant-api03-" + "R8" * 30 + " here",
                "sk-ant-api03-" + "R8" * 30, ()),
}


def leaked(secret, *texts, n=N):
    """The first run of ``n`` characters of ``secret`` found in ``texts``
    (line breaks ignored on both sides), or None."""
    hay = "".join(t for t in texts if t).replace("\n", "")
    s = secret.replace("\n", "")
    for i in range(len(s) - n + 1):
        if s[i:i + n] in hay:
            return s[i:i + n]
    return None


def item_texts(items):
    out = []
    for it in items:
        out.append(it.get("text") or "")
        tool = it.get("tool") or {}
        out.append(tool.get("summary") or "")
    return out


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.realpath(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.dir, "pm.db"), "PM_SECRETS": "file"})
        env.start()
        self.addCleanup(env.stop)
        transcripts._INDEX.clear()
        self.n = 0

    def write(self, text, name=None, age=60, mode="w"):
        self.n += 1
        p = os.path.join(self.dir, name or "t%d.log" % self.n)
        with open(p, mode if isinstance(text, str) else mode + "b") as f:
            f.write(text)
        t = time.time() - age
        os.utime(p, (t, t))
        return p

    def read_all(self, path, limit=transcripts.PAGE_MAX, keys=()):
        out, cursor = [], None
        while True:
            page = transcripts.read(path, after=cursor, limit=limit,
                                    final=True, keys=keys)
            self.assertTrue(page["ok"], page)
            out += page["items"]
            if not page["more"] or page["next"] == cursor:
                return out
            cursor = page["next"]

    def assertMasked(self, secret, items, msg=""):
        frag = leaked(secret, *item_texts(items))
        self.assertIsNone(frag, "%s: %r of the secret was returned"
                          % (msg, frag))


# ---------------------------------------------------------------- blocks

class TestOutputBlocks(Tmp):
    """A key block in a plain log, across each reason a block ends."""

    def check(self, text, secret, msg, **kw):
        p = self.write(text)
        items = self.read_all(p, **kw)
        self.assertMasked(secret, items, msg)
        self.assertIn("after the key", "\n".join(item_texts(items)), msg)
        return items

    def test_across_the_line_cap(self):
        for name, (key, secret) in PEMS.items():
            n = key.count("\n") + 1
            for before in range(BLOCK_LINES - n, BLOCK_LINES + 1, 3):
                with self.subTest(key=name, before=before):
                    text = "".join("line %d\n" % k for k in range(before))
                    items = self.check(text + key + "\nafter the key\n",
                                       secret, "%s at line %d" % (name, before))
                    if 0 < before < BLOCK_LINES:
                        self.assertGreater(len(items), 1)   # it was cut

    def test_across_the_character_cap(self):
        key, secret = PEMS["rsa"]
        for width in range(BLOCK_CHARS - len(key) - 10, BLOCK_CHARS, 97):
            with self.subTest(width=width):
                self.check("y" * width + "\n" + key + "\nafter the key\n",
                           secret, "after %d characters" % width)

    def test_across_a_blank_line(self):
        for name in ("rsa-encrypted", "pgp"):
            key, secret = PEMS[name]
            with self.subTest(key=name):
                self.check(key + "\nafter the key\n", secret, name)
        key, secret = PEMS["rsa"]
        lines = key.split("\n")
        for at in range(1, len(lines)):
            with self.subTest(blank_at=at):
                text = "\n".join(lines[:at] + [""] + lines[at:])
                self.check(text + "\nafter the key\n", secret, "blank %d" % at)

    def test_across_a_json_event(self):
        key, secret = PEMS["pkcs8"]
        lines = key.split("\n")
        event = json.dumps({"type": "system", "subtype": "status",
                            "status": "working"})
        for at in range(1, len(lines)):
            with self.subTest(event_at=at):
                text = "\n".join(lines[:at] + [event] + lines[at:])
                self.check(text + "\nafter the key\n", secret, "event %d" % at)

    def test_across_a_time_gap_while_live(self):
        key, secret = PEMS["openssh"]
        lines = key.split("\n")
        for at in range(1, len(lines)):
            with self.subTest(gap_at=at):
                transcripts._INDEX.clear()
                p = self.write("\n".join(lines[:at]) + "\n", age=0)
                now = [time.time()]
                with mock.patch.object(transcripts.time, "time",
                                       lambda: now[0]):
                    first = transcripts.read(p)
                    now[0] += transcript_plain.GAP + 1   # the block ends
                    first2 = transcripts.read(p, after=first["next"])
                    with open(p, "a") as f:
                        f.write("\n".join(lines[at:]) + "\nafter the key\n")
                    os.utime(p, (now[0], now[0]))
                    now[0] += transcript_plain.GAP + 1
                    second = transcripts.read(p, after=first2["next"])
                    again = transcripts.read(p)          # a new viewer
                got = first["items"] + first2["items"] + second["items"]
                self.assertGreaterEqual(len(got), 2)     # two blocks
                self.assertMasked(secret, got, "live, gap at %d" % at)
                self.assertMasked(secret, again["items"], "reread %d" % at)

    def test_header_name_ends_a_block_value_starts_the_next(self):
        p = self.write("".join("h %d\n" % k for k in range(BLOCK_LINES - 1))
                       + "Authorization: Bearer\n  " + OPAQUE + "\nok\n")
        items = self.read_all(p)
        self.assertMasked(OPAQUE, items)
        self.assertEqual(items[-1]["text"].split("\n")[-1], "ok")

    def test_the_mask_cannot_be_skipped_by_a_later_cut(self):
        """Raw text never reaches the cutter: it refuses anything but
        masked text, and while a transcript full of secrets is read every
        text it is given is already masked."""
        with self.assertRaises(TypeError):
            transcript_mask._cut("raw text " * 1000, 100)
        key, secret = PEMS["rsa"]
        lines = "".join("line %d\n" % k for k in range(95)) + key + "\n"
        tool = json.dumps({"type": "user", "sessionId": "s", "message": {
            "role": "user", "content": [{"type": "tool_result",
                                         "tool_use_id": "t",
                                         "content": "z " * 9000 + key}]}})
        p = self.write(lines + tool + "\n" + "w" * 9000 + key + "\n")
        seen = []
        real = transcript_mask._cut

        def spy(text, cap):
            seen.append(text)
            return real(text, cap)

        with mock.patch.object(transcript_mask, "_cut", spy):
            items = self.read_all(p)
        self.assertTrue(seen)
        self.assertIsNone(leaked(secret, *seen))
        self.assertMasked(secret, items)


# ---------------------------------------------------------------- pages

class TestPagesAndCursors(Tmp):
    def make(self):
        key, secret = PEMS["rsa"]
        # Small blocks (blank-line separated) so pages, tails and index
        # checkpoints fall everywhere, then a key across a block cut.
        text = "".join("note %d\n\n" % k for k in range(150))
        text += "".join("x %d\n" % k for k in range(90)) + key + "\n"
        text += "".join("tail %d\n\n" % k for k in range(120))
        return self.write(text), secret, text

    def test_every_page_size(self):
        p, secret, _ = self.make()
        for limit in (1, 2, 3, 7, 151, 152):
            with self.subTest(limit=limit):
                self.assertMasked(secret, self.read_all(p, limit=limit))

    def test_every_tail(self):
        p, secret, _ = self.make()
        total = transcripts.read(p, final=True)["total"]
        self.assertGreater(len(transcripts._INDEX[os.path.realpath(p)]
                               .marks), 2)       # checkpoints are used
        for tail in range(1, total + 1, 3):
            with self.subTest(tail=tail):
                page = transcripts.read(p, tail=tail, final=True)
                self.assertMasked(secret, page["items"])

    def test_cursors_pm_did_not_give_out(self):
        p, secret, text = self.make()
        data = text.encode()
        transcripts.read(p, final=True)
        key_at = data.index(b"-----BEGIN")
        for off in range(key_at - 200, key_at + 1400, 5):
            with self.subTest(offset=off):
                page = transcripts.read(p, after="%d:0" % off, final=True,
                                        limit=3)
                self.assertTrue(page["ok"])
                self.assertMasked(secret, page["items"], "at %d" % off)

    def test_a_token_from_the_middle_of_a_line(self):
        tok = "sk-proj-" + "ABCDEFGH" * 6
        p = self.write("hello OPENAI_API_KEY=%s\nbye\n" % tok)
        transcripts.read(p, final=True)
        for off in range(1, 40):
            with self.subTest(offset=off):
                page = transcripts.read(p, after="%d:0" % off, final=True)
                self.assertMasked(tok, page["items"])


class TestLiveReads(Tmp):
    def test_a_key_written_in_pieces(self):
        """Polled after every chunk (with the partial last line waiting),
        each block shown as soon as it is complete."""
        key, secret = PEMS["ec"]
        data = ("start\n" + key + "\nafter the key\n").encode()
        for step in (7, 33, 64, 101):
            with self.subTest(step=step):
                transcripts._INDEX.clear()
                p = self.write(b"", age=0)
                now = [time.time()]
                got, cursor = [], None
                with mock.patch.object(transcripts.time, "time",
                                       lambda: now[0]):
                    for k in range(0, len(data), step):
                        with open(p, "ab") as f:
                            f.write(data[k:k + step])
                        os.utime(p, (now[0], now[0]))
                        now[0] += transcript_plain.GAP + 0.5
                        page = transcripts.read(p, after=cursor)
                        got += page["items"]
                        cursor = page["next"]
                self.assertMasked(secret, got, "step %d" % step)
                self.assertIn("after the key", "\n".join(item_texts(got)))


# ---------------------------------------------------------------- long items

class TestLongItems(unittest.TestCase):
    """The head and tail of a long text around the cut marker."""

    SECRETS = dict(LONG, **{k: (v[0], v[1], ()) for k, v in PEMS.items()
                            if k in ("rsa", "openssh", "pgp")})

    def run_cut(self, size, where):
        head = CAP - CAP // 4
        for name, (text, secret, keys) in self.SECRETS.items():
            for off in range(-len(text) - 40, 41, max(31, len(text) // 23)):
                at = head + off if where == "head" else size - CAP // 4 + off
                at = max(0, at)
                body = ("a b " * size)[:at] + " " + text + " "
                body += ("c d " * size)[:max(0, size - len(body))]
                with self.subTest(secret=name, offset=off, size=size):
                    out, cut = mask_cut(body, CAP, keys)
                    self.assertEqual(cut, len(body) > CAP)
                    self.assertIsNone(leaked(secret, out), "%s %s %d" % (
                        name, where, off))
                    self.assertLess(len(out), CAP + 200)

    def test_across_the_head_cut_of_a_very_long_text(self):
        self.run_cut(CAP * 5, "head")

    def test_across_the_tail_cut_of_a_very_long_text(self):
        self.run_cut(CAP * 5, "tail")

    def test_across_the_cuts_of_a_text_masked_whole(self):
        self.run_cut(CAP * 2, "head")
        self.run_cut(CAP * 2, "tail")

    def test_a_huge_run_across_the_cut_goes_whole(self):
        blob = b64(200000, url=True)
        out, _ = mask_cut("x " * 4000 + blob + " end", CAP)
        self.assertIsNone(leaked(blob[-30000:], out, n=16))
        self.assertTrue(out.endswith(" end"))

    def test_key_block_whose_end_is_kept(self):
        key, secret = PEMS["rsa"]
        out, _ = mask_cut("z " * 8000 + key + "\nok", CAP)
        self.assertIsNone(leaked(secret, out))
        self.assertTrue(out.endswith("[masked]\nok"))


class TestToolCalls(Tmp):
    def line(self, cmd):
        return json.dumps({"type": "assistant", "sessionId": "s", "message": {
            "role": "assistant", "content": [{
                "type": "tool_use", "id": "t1", "name": "Bash",
                "input": {"command": cmd, "description": "run it"}}]}})

    def test_summary_and_input_across_their_cuts(self):
        for name, (text, secret, keys) in LONG.items():
            for pad in range(60, 130, 9):
                with self.subTest(secret=name, pad=pad):
                    transcripts._INDEX.clear()
                    cmd = "echo " + "x" * pad + " " + text + " | cat"
                    p = self.write(self.line(cmd) + "\n")
                    items = self.read_all(p, keys=keys)
                    self.assertEqual(items[0]["kind"], "tool_call")
                    self.assertMasked(secret, items)

    def test_input_and_result_each_masked(self):
        key, secret = PEMS["pkcs8"]
        result = json.dumps({"type": "user", "sessionId": "s", "message": {
            "role": "user", "content": [{"type": "tool_result",
                                         "tool_use_id": "t1",
                                         "content": key}]}})
        p = self.write(self.line("printf '%s'" % key) + "\n" + result + "\n")
        items = self.read_all(p)
        self.assertEqual([it["kind"] for it in items],
                         ["tool_call", "tool_result"])
        self.assertMasked(secret, items)


class TestEscapedNewlines(Tmp):
    def test_json_string_holding_a_key(self):
        key, secret = PEMS["pkcs8"]
        account = {"type": "service_account", "private_key_id": "abc123def",
                   "private_key": key + "\n", "client_email": "a@b.c"}
        one = json.dumps(account)
        self.assertIn("\\n", one)
        for pad in (0, 2000, 3500, 9000):
            with self.subTest(pad=pad):
                # Unknown JSON as a plain line (cut when long), and inside
                # a tool result (decoded).
                p = self.write("p" * pad + " " + one + "\n" +
                               json.dumps({"type": "user", "sessionId": "s",
                                           "message": {"role": "user",
                                                       "content": one}})
                               + "\n")
                items = self.read_all(p)
                self.assertEqual(len(items), 2)
                self.assertMasked(secret, items)
                self.assertMasked(secret.replace("\n", "\\n"), items)


# ---------------------------------------------------------------- outputs

class TestArchiveAndCLI(Tmp):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.upsert_project(conn, "alpha")
        db.add_task(conn, "alpha", "api", "Build the API")
        conn.close()

    def pm(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli.main(["--repo", self.dir, "-p", "alpha"] + list(argv))
        return code, buf.getvalue()

    def test_cli_and_archive(self):
        key, secret = PEMS["rsa"]
        text = "".join("x %d\n" % k for k in range(80)) + key + "\nafter\n"
        tool = json.dumps({"type": "user", "sessionId": "s", "message": {
            "role": "user", "content": [{"type": "tool_result",
                                         "tool_use_id": "t",
                                         "content": "z " * 9000 + key}]}})
        src = self.write(text + tool + "\n", name="transcript.log")
        code, out = self.pm("run", "start", "api", "--transcript", src)
        self.assertEqual(code, 0, out)
        for argv in (("run", "transcript", "api"),
                     ("run", "transcript", "api", "--tail", "2"),
                     ("--json", "run", "transcript", "api")):
            code, out = self.pm(*argv)
            self.assertEqual(code, 0, out)
            self.assertIsNone(leaked(secret, out.replace("\\n", "\n")), argv)
        code, out = self.pm("run", "finish", "api", "--outcome", "ok")
        self.assertIn("transcript archived", out)
        arch = transcripts.archive_path("alpha", "api", 1)
        with open(arch, encoding="utf-8") as f:
            self.assertIsNone(leaked(secret, f.read().replace("\\n", "\n")))
        code, out = self.pm("--json", "run", "transcript", "api")
        self.assertIn('"archived"', out)
        self.assertIsNone(leaked(secret, out.replace("\\n", "\n")))
        # The CLI's own cuts work on masked text.
        items = self.read_all(src)
        self.assertIsNone(leaked(secret, *[runs_cli.fmt_item(it, 40)
                                           for it in items]))


class TestLogCommands(unittest.TestCase):
    """``pm worker logs`` / ``pm squad logs``: the last N lines of the
    last 256 KB of a log, raw or summarised."""

    def test_raw_lines_across_the_tail_cuts(self):
        for name, (key, secret) in PEMS.items():
            lines = ("a\nb\n" + key + "\nafter").split("\n")
            for start in range(len(lines)):
                for n in (3, 10, 1000):
                    with self.subTest(key=name, start=start, n=n):
                        got = transcript_mask.mask_lines(lines[start:])[-n:]
                        self.assertIsNone(leaked(secret, "\n".join(got)))
                        self.assertEqual(got[-1], "after")

    def test_summary_lines_mask_before_they_cut(self):
        for name, (text, secret, keys) in LONG.items():
            if keys:
                continue
            for pad in range(90, 160, 7):
                ev = {"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "x" * pad + " " + text}]}}
                got = squad_runtime.summarize([json.dumps(ev)])
                with self.subTest(secret=name, pad=pad):
                    self.assertIsNone(leaked(secret, *got))

    def test_the_commands_mask(self):
        from pmtool import worker_runtime
        key, secret = PEMS["rsa"]
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        log = os.path.join(d, "transcript.log")
        with open(log, "w") as f:
            f.write("x\n" * 10 + key + "\nOPENAI_API_KEY=" + LONG["sk"][1] +
                    "\ndone\n")
        args = mock.Mock(slug="w", lines=5, raw=True, name="s")
        ctx = mock.Mock()
        with mock.patch.object(worker_runtime, "_require_state",
                               lambda c, s: (s, {"transcript": log})), \
                mock.patch.object(transcript_mask, "model_keys",
                                  lambda conn: ()):
            data, text = worker_runtime.cmd_logs(ctx, args)
        self.assertIsNone(leaked(secret, text))
        self.assertIsNone(leaked(LONG["sk"][1], text))
        self.assertTrue(text.endswith("done"))
        with mock.patch.object(squad_runtime, "_require_squad",
                               lambda c, n: {"name": n}), \
                mock.patch.object(squad_runtime, "read_state",
                                  lambda p, n: {}), \
                mock.patch.object(squad_runtime, "lead_log",
                                  lambda p, s, st: log), \
                mock.patch.object(transcript_mask, "model_keys",
                                  lambda conn: ()):
            data, text = squad_runtime.cmd_logs(ctx, args)
        self.assertIsNone(leaked(secret, text))
        self.assertIsNone(leaked(LONG["sk"][1], text))


class TestRequestFailure(unittest.TestCase):
    """A failed request-assistant run quotes its last text (head kept) and
    its stderr's tail (tail kept) in the request thread."""

    def test_quotes_are_masked_before_they_are_cut(self):
        from pmtool import assistant
        key, secret = PEMS["rsa"]
        said = []
        for text, sec in ((LONG["bearer"][0], OPAQUE), (key, secret)):
            for pad in range(assistant.TEXT_KEEP - len(text),
                             assistant.TEXT_KEEP + 1, 211):
                with mock.patch.object(assistant, "_say",
                                       lambda c, p, r, who, m: said.append(m)), \
                        mock.patch.object(assistant.rs, "update_request"), \
                        mock.patch.object(transcript_mask, "model_keys",
                                          lambda conn: ()):
                    lines = text.split("\n")
                    tail = "\n".join(lines[len(lines) // 2:])   # cut log
                    assistant._fail(None, "p", 1, "crash",
                                    "q" * pad + " " + text,
                                    tail + "\n" + "e" * pad + " " + text)
                m = said[-1]
                with self.subTest(pad=pad):
                    self.assertIsNone(leaked(sec, m["text"], m["detail"]))


# ---------------------------------------------------------------- negative

class TestNotOverMasked(Tmp):
    def test_ordinary_text_stays(self):
        cert = pem("CERTIFICATE", 600)[0]
        texts = [
            cert,                                   # public: stays
            "-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYI\n"
            "-----END PUBLIC KEY-----",
            "ssh-keygen wrote the private key to ~/.ssh/id_ed25519",
            "check for '-----END RSA PRIVATE KEY-----' at the end",
            "eyJustin said hi. version 1.2.3.4 and a.b.c",
            "Authorization header is missing",
            "max_tokens=500 tokens=12 input_tokens: 40",
            "b64 " + b64(300),                      # base64, no key around it
        ]
        for t in texts:
            with self.subTest(text=t[:40]):
                self.assertEqual(mask(t), t)
                self.assertEqual(mask_cut(t, CAP)[0], t)

    def test_lines_after_a_key_block_are_shown(self):
        key, _ = PEMS["rsa"]
        tail = ["visible %d" % k for k in range(300)]
        p = self.write("".join("x %d\n" % k for k in range(95)) + key + "\n"
                       + "\n".join(tail) + "\n")
        shown = "\n".join(it["text"] for it in self.read_all(p))
        for line in tail:
            self.assertIn(line, shown)
        self.assertEqual(shown.count("[masked]"), 2)   # one per block

    def test_a_block_with_no_end_line_stops_after_a_while(self):
        lines = ["-----BEGIN RSA PRIVATE KEY-----"] + [
            "no end line here %05d" % k for k in range(5000)]
        p = self.write("\n".join(lines) + "\n")
        shown = "\n".join(it["text"] for it in self.read_all(p))
        self.assertNotIn("no end line here 00010", shown)
        self.assertIn("no end line here 04999", shown)

    def test_a_header_name_then_an_ordinary_line_in_another_block(self):
        p = self.write("".join("h %d\n" % k for k in range(BLOCK_LINES - 1))
                       + "ran: done\nthe next line\n")
        shown = "\n".join(it["text"] for it in self.read_all(p))
        self.assertIn("the next line", shown)


if __name__ == "__main__":
    unittest.main()
