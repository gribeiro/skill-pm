"""Antigravity support: root ``plugin.json``, skill frontmatter, agent
detection (``ANTIGRAVITY_AGENT`` / ``ANTIGRAVITY_*``), and Antigravity
``transcript.jsonl`` parsing and root allow-listing."""

import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import pmtool
from pmtool import (db, plugin_trust, runs, squad_runtime, text_mask,
                    transcripts)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED_PLUGIN_FIELDS = frozenset((
    "name", "displayName", "version", "description", "logo",
    "suggestedPrompts", "author", "homepage", "repository", "disabled",
))


class ManifestAndSkillTest(unittest.TestCase):
    def test_plugin_manifest_is_valid(self):
        path = os.path.join(ROOT, "plugin.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertIsInstance(data, dict)
        unknown = set(data) - ALLOWED_PLUGIN_FIELDS
        self.assertEqual(unknown, set(), "unknown plugin.json keys: %s" % unknown)
        self.assertRegex(data["name"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertEqual(data["version"], pmtool.__version__)
        self.assertTrue(data["description"].strip())
        logo = data.get("logo")
        self.assertTrue(logo and not logo.startswith("/")
                        and "://" not in logo)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, logo)), logo)
        prompts = data.get("suggestedPrompts") or []
        self.assertGreaterEqual(len(prompts), 1)
        self.assertLessEqual(len(prompts), 3)
        self.assertTrue(all(isinstance(p, str) and p.strip() for p in prompts))

    def test_skill_frontmatter_matches_folder(self):
        skill = os.path.join(ROOT, "skills", "pm", "SKILL.md")
        with open(skill, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("---\n"))
        end = text.index("\n---\n", 4)
        fm = text[4:end]
        m_name = re.search(r"^name:\s*(\S+)\s*$", fm, re.M)
        m_desc = re.search(r"^description:\s*(.+)$", fm, re.M)
        self.assertIsNotNone(m_name)
        self.assertEqual(m_name.group(1), "pm")
        self.assertIsNotNone(m_desc)
        self.assertTrue(m_desc.group(1).strip())


class AgentDetectionTest(unittest.TestCase):
    def test_plugin_trust_refuses_antigravity_agent(self):
        env = {"ANTIGRAVITY_AGENT": "1", plugin_trust.TRUST_ENV: "1"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(plugin_trust, "terminals",
                                  lambda: [("stdin", True), ("stdout", True)]):
            # Run inside an agent (Claude Code, a worker), its markers are
            # set too and would be reported first.
            for k in plugin_trust.AGENT_ENVS:
                if k != "ANTIGRAVITY_AGENT":
                    os.environ.pop(k, None)
            why = plugin_trust.trust_problem()
        self.assertIsNotNone(why)
        self.assertIn("ANTIGRAVITY_AGENT is set", why)

    def test_text_mask_treats_antigravity_as_agent(self):
        class TTY(io.StringIO):
            def isatty(self):
                return True

        tty = TTY()
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in plugin_trust.AGENT_ENVS:
                os.environ.pop(k, None)
            self.assertFalse(text_mask.agent_env())
            self.assertEqual(text_mask.cli_writer(None, tty), text_mask.USER)
            os.environ["ANTIGRAVITY_AGENT"] = "1"
            self.assertTrue(text_mask.agent_env())
            self.assertEqual(text_mask.cli_writer(None, tty), text_mask.AGENT)

    def test_lead_env_drops_antigravity_session_vars(self):
        base = {
            "PATH": "/usr/bin:/bin",
            "ANTIGRAVITY_AGENT": "1",
            "ANTIGRAVITY_CONVERSATION_ID": "conv-123",
            "ANTIGRAVITY_CSRF_TOKEN": "csrf-secret",
            "ANTIGRAVITY_LS_ADDRESS": "localhost:5387",
            "ANTIGRAVITY_APP_DATA_DIR": "/tmp/agy",
            "ANTHROPIC_API_KEY": "keep-me",
        }
        env, overrides, dropped = squad_runtime.lead_env(base)
        self.assertEqual(env["PM_AGENT"], "1")
        self.assertEqual(overrides["PM_AGENT"], "1")
        self.assertEqual(env["ANTHROPIC_API_KEY"], "keep-me")
        for k in ("ANTIGRAVITY_AGENT", "ANTIGRAVITY_CONVERSATION_ID",
                  "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS",
                  "ANTIGRAVITY_APP_DATA_DIR"):
            self.assertNotIn(k, env)
            self.assertIn(k, dropped)


class AntigravityTranscriptTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = os.path.realpath(self._tmp.name)
        self.app_data = os.path.join(self.dir, "agy-data")
        self.log_dir = os.path.join(self.app_data, "brain", "conv-1",
                                    ".system_generated", "logs")
        os.makedirs(self.log_dir)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(self.dir, "pm.db"),
            "PM_SECRETS": "file",
            "ANTIGRAVITY_APP_DATA_DIR": self.app_data,
        })
        env.start()
        self.addCleanup(env.stop)
        transcripts._INDEX.clear()

    def write_log(self, lines):
        path = os.path.join(self.log_dir, "transcript.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for obj in lines:
                f.write(json.dumps(obj) + "\n")
        return path

    def test_parses_steps_masks_secrets_and_archives(self):
        path = self.write_log([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
             "status": "DONE", "created_at": "2026-11-27T19:25:09Z",
             "content": "Fix bug; ignore sk-ant-api03-FAKE1234567890abcdef"},
            {"step_index": 1, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
             "status": "DONE", "created_at": "2026-11-27T19:25:10Z",
             "content": "Reminder: run checks"},
            {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE",
             "status": "DONE", "created_at": "2026-11-27T19:25:11Z",
             "thinking": "Checking tests first.",
             "tool_calls": [
                 {"name": "run_command", "args": {
                     "CommandLine": "\"pm test /work/repo\"",
                     "toolSummary": "\"Run tests\""}}
             ]},
            {"step_index": 3, "source": "MODEL", "type": "GENERIC",
             "status": "DONE", "created_at": "2026-11-27T19:25:12Z",
             "content": "Command exited with code 0\nPASS"},
            {"step_index": 4, "source": "MODEL", "type": "GENERIC",
             "status": "ERROR", "created_at": "2026-11-27T19:25:13Z",
             "content": "Command exited with code 1"},
            {"step_index": 5, "source": "MODEL", "type": "PLANNER_RESPONSE",
             "status": "DONE", "created_at": "2026-11-27T19:25:14Z",
             "content": "Done and tested."},
        ])
        self.assertEqual(transcripts.resolve(path), path)
        page = transcripts.read(path)
        self.assertTrue(page["ok"])
        got = [(it["kind"], it["role"]) for it in page["items"]]
        self.assertEqual(got, [
            ("text", "user"),
            ("system", "system"),
            ("text", "thinking"),
            ("tool_call", "assistant"),
            ("tool_result", "tool"),
            ("error", "tool"),
            ("text", "assistant"),
        ])
        self.assertNotIn("FAKE1234567890", page["items"][0]["text"])
        self.assertIn("[masked]", page["items"][0]["text"])
        tc = page["items"][3]
        self.assertEqual(tc["tool"], {"name": "run_command",
                                      "summary": "pm test /work/repo"})
        self.assertEqual(page["items"][6]["text"], "Done and tested.")
        self.assertEqual(page["counts"],
                         {"messages": 2, "tool_calls": 1, "errors": 1,
                          "output": 0})

        # Recording and archiving a run works end to end.
        conn = db.connect()
        self.addCleanup(conn.close)
        db.upsert_project(conn, "demo")
        db.add_task(conn, "demo", "agy-task", "Task")
        runs.start_run(conn, "demo", "agy-task", model="opus")
        rec = transcripts.record(conn, "demo", "agy-task", path)
        self.assertEqual(rec["transcript"], path)
        fin = runs.finish_run(conn, "demo", "agy-task", "ok")
        self.assertEqual(fin["archive"]["items"], 7)


if __name__ == "__main__":
    unittest.main()
