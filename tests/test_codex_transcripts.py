"""Codex session transcripts: the folder pm reads them from, finding one
by thread id, reading its lines, and ``pm run attach --codex-thread``
(pmtool/transcript_codex.py, pmtool/transcripts.py, pmtool/runs_cli.py).

Every file is a fixture written into a temp HOME: the real
``~/.codex/sessions`` is never read. The line shapes follow Codex's
published rollout format; they were not taken from a real session."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from pmtool import cli, db, plugin_trust, transcript_codex, transcripts

THREAD = "0199a0b1-2c3d-7e4f-8a9b-0c1d2e3f4a5b"


def rollout_lines():
    ts = "2026-12-01T10:00:%02dZ"
    return [
        {"timestamp": ts % 0, "type": "session_meta",
         "payload": {"id": THREAD, "cwd": "/work/textkit",
                     "cli_version": "0.50.0", "model_provider": "openai"}},
        {"timestamp": ts % 1, "type": "turn_context",
         "payload": {"cwd": "/work/textkit", "model": "gpt-5"}},
        {"timestamp": ts % 2, "type": "response_item",
         "payload": {"type": "message", "role": "user", "content": [
             {"type": "input_text",
              "text": "<environment_context>cwd</environment_context>"}]}},
        {"timestamp": ts % 3, "type": "response_item",
         "payload": {"type": "message", "role": "user", "content": [
             {"type": "input_text", "text": "Fix top_words."}]}},
        {"timestamp": ts % 4, "type": "event_msg",
         "payload": {"type": "user_message", "message": "Fix top_words."}},
        {"timestamp": ts % 5, "type": "response_item",
         "payload": {"type": "reasoning", "summary": [
             {"type": "summary_text", "text": "Look at words.py first."}],
             "encrypted_content": "xxx"}},
        {"timestamp": ts % 6, "type": "response_item",
         "payload": {"type": "function_call", "name": "shell",
                     "call_id": "call_1", "arguments": json.dumps(
                         {"command": ["bash", "-lc", "cat textkit/words.py"],
                          "workdir": "/work/textkit"})}},
        {"timestamp": ts % 7, "type": "response_item",
         "payload": {"type": "function_call_output", "call_id": "call_1",
                     "output": json.dumps({"output": "def words(text):",
                                           "metadata": {"exit_code": 0}})}},
        {"timestamp": ts % 8, "type": "response_item",
         "payload": {"type": "message", "role": "assistant", "content": [
             {"type": "output_text", "text": "Done: top_words ignores case."}]}},
        {"timestamp": ts % 9, "type": "event_msg",
         "payload": {"type": "error", "message": "stream disconnected"}},
        {"timestamp": ts % 10, "type": "compacted",
         "payload": {"message": "summary"}},
    ]


class CodexCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home = os.path.join(self.tmp, "home")
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS and k != "CODEX_HOME"}
        env.update(HOME=self.home, PM_DB=os.path.join(self.tmp, "pm.db"),
                   PM_HOME=os.path.join(self.tmp, "pmhome"),
                   PM_SECRETS="file", GIT_CONFIG_GLOBAL=os.devnull)
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        transcripts._INDEX.clear()

    def write_rollout(self, root=None, thread=THREAD, day="2026/12/01",
                      lines=None):
        root = root or os.path.join(self.home, ".codex", "sessions")
        d = os.path.join(root, *day.split("/"))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "rollout-2026-12-01T10-00-00-%s.jsonl"
                            % thread)
        with open(path, "w") as f:
            for obj in lines or rollout_lines():
                f.write(json.dumps(obj) + "\n")
        return path


class CodexSessionsFolderTest(CodexCase):
    def test_codex_sessions_is_an_allowed_root(self):
        path = self.write_rollout()
        roots = transcripts.allowed_roots()
        self.assertIn(os.path.realpath(os.path.join(self.home, ".codex",
                                                    "sessions")), roots)
        self.assertEqual(transcripts.resolve(path), os.path.realpath(path))
        # Only sessions/, not the rest of Codex's folder (its config, its
        # auth file). The temp HOME is itself under an allowed temp folder,
        # so this checks the root list, not resolve().
        self.assertNotIn(os.path.realpath(os.path.join(self.home, ".codex")),
                         roots)

    def test_codex_home_moves_it(self):
        alt = os.path.join(self.tmp, "codexhome")
        os.environ["CODEX_HOME"] = alt
        path = self.write_rollout(root=os.path.join(alt, "sessions"))
        self.assertEqual(transcript_codex.sessions_dir(),
                         os.path.join(alt, "sessions"))
        self.assertIn(os.path.realpath(os.path.join(alt, "sessions")),
                      transcripts.allowed_roots())
        self.assertEqual(transcript_codex.find(THREAD), path)

    def test_find_by_thread_id(self):
        old = self.write_rollout(day="2026/11/30")
        new = self.write_rollout(day="2026/12/01")
        os.utime(old, (1, 1))
        self.assertEqual(transcript_codex.find(THREAD), new)
        with self.assertRaises(ValueError) as e:
            transcript_codex.find("0199-no-such-thread")
        self.assertIn("no Codex session file", str(e.exception))
        self.assertIn("--codex-thread \"$CODEX_THREAD_ID\"", str(e.exception))
        for bad in ("../x", "a/b", "*", "", "x" * 200):
            with self.assertRaises(ValueError):
                transcript_codex.find(bad)


class CodexReaderTest(CodexCase):
    def test_items(self):
        page = transcripts.read(self.write_rollout())
        self.assertTrue(page["ok"], page)
        got = [(it["kind"], it["role"]) for it in page["items"]]
        self.assertEqual(got, [
            ("system", "system"),      # session_meta
            ("system", "user"),        # environment context
            ("text", "user"),
            ("text", "thinking"),
            ("tool_call", "assistant"),
            ("tool_result", "tool"),
            ("text", "assistant"),
            ("error", "system"),
            ("system", "system")])     # compacted
        items = page["items"]
        self.assertIn("Codex session started", items[0]["text"])
        self.assertIn("version 0.50.0", items[0]["text"])
        call = items[4]
        self.assertEqual(call["tool"]["name"], "shell")
        self.assertIn("bash -lc cat textkit/words.py",
                      call["tool"]["summary"])
        self.assertEqual(call["ref"], "call_1")
        res = items[5]
        self.assertEqual(res["text"], "def words(text):")
        self.assertEqual((res["ref"], res["tool"]["name"]),
                         ("call_1", "shell"))
        self.assertEqual(items[6]["text"], "Done: top_words ignores case.")
        self.assertEqual(items[2]["ts"], "2026-12-01T10:00:03Z")
        self.assertEqual(page["counts"]["output"], 0)

    def test_secrets_are_masked(self):
        key = "sk-ant-api03-" + "A" * 90
        lines = rollout_lines()[:1] + [
            {"timestamp": "2026-12-01T10:00:01Z", "type": "response_item",
             "payload": {"type": "function_call_output", "call_id": "c",
                         "output": "ANTHROPIC_API_KEY=" + key}}]
        page = transcripts.read(self.write_rollout(lines=lines))
        self.assertNotIn(key, json.dumps(page["items"]))

    def test_unknown_lines_are_output_not_dropped(self):
        lines = rollout_lines()[:1] + [
            {"timestamp": "t", "type": "response_item", "payload": "odd"},
            {"timestamp": "t", "type": "brand_new_kind", "payload": {}}]
        page = transcripts.read(self.write_rollout(lines=lines),
                                final=True)
        kinds = [it["kind"] for it in page["items"]]
        self.assertEqual(kinds[0], "system")
        self.assertIn("output", kinds)


class CodexAttachCliTest(CodexCase):
    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--repo", self.tmp, "-p", "alpha"] + list(argv))
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.upsert_project(conn, "alpha")
        db.add_task(conn, "alpha", "api", "Build the API")
        conn.close()

    def test_attach_by_thread_and_read_it(self):
        path = self.write_rollout()
        code, out, err = self.pm("run", "start", "api", "--model", "gpt-5")
        self.assertEqual(code, 0, err)
        code, out, err = self.pm("--json", "run", "attach", "api",
                                 "--codex-thread", THREAD)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["transcript"],
                         os.path.realpath(path))
        code, out, err = self.pm("run", "transcript", "api")
        self.assertEqual(code, 0, err)
        self.assertIn("Done: top_words ignores case.", out)
        self.assertNotIn('"type": "response_item"', out)

    def test_attach_errors(self):
        self.pm("run", "start", "api")
        code, _, err = self.pm("run", "attach", "api", "--codex-thread",
                               "0199-missing")
        self.assertEqual(code, 2)
        # (The id itself may be masked in error text: it looks like a key.)
        self.assertIn("no Codex session file for thread", err)
        code, _, err = self.pm("run", "attach", "api")  # one is required
        self.assertEqual(code, 2)
        self.assertIn("--transcript", err)
        code, _, err = self.pm("run", "attach", "api", "--transcript", "/x",
                               "--codex-thread", THREAD)
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err)


if __name__ == "__main__":
    unittest.main()
