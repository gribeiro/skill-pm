"""Codex sub-agents run on the session's model, and the run says which
(task hosts-codex-subagents-inherit-model; docs/hosts.md, "Which model a
sub-agent runs on"; pmtool/run_model.py).

- ``pm route``'s line for Codex follows the launch plan: ``pm worker
  launch`` (``--runner claude`` for Opus) when a runner can start the
  model, else "the task stays ready"; the session's own model
  (``session_model``) is only what a sub-agent would run on;
- ``pm run start`` without ``--model`` in Codex records ``inherit`` and a
  note instead of the routed model that never ran; elsewhere it records
  the routed model as before;
- the model the transcript names (a Codex session file's ``turn_context``,
  a Claude Code ``assistant`` line, pm's archived copy) is recorded as
  ``model_used`` when the transcript is attached and when it is archived.

Synthetic files only: invented model names, no real session file, no host.
"""

import json
import os
from unittest import mock

from pmtool import model_registry, routing, run_model
from tests.test_task_model_routing import CLICase, StoreCase

CODEX_ID = "0b0e5000-0000-4000-8000-00000000c0de"


def line(obj):
    return (json.dumps(obj) + "\n").encode()


def rollout(*models, tokens=True):
    """A Codex session file's lines: a parent's history, then the
    sub-agent's turns on ``models``."""
    out = [line({"type": "session_meta", "payload": {"id": "parent"}}),
           line({"type": "turn_context", "payload": {"model": "zz-parent-1"}}),
           line({"type": "session_meta", "payload": {"id": "sub"}})]
    for m in models:
        out.append(line({"type": "turn_context", "payload": {"model": m}}))
        out.append(line({"type": "response_item", "payload": {
            "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": "done"}]}}))
    if tokens:
        out.append(line({"type": "event_msg", "payload": {
            "type": "token_count", "info": {"total_token_usage": {
                "input_tokens": 120, "cached_input_tokens": 20,
                "output_tokens": 7}}}}))
    return out


class ModelFromLinesTest(StoreCase):
    def test_codex_last_turn_wins_over_the_parents_history(self):
        self.assertEqual(run_model.from_lines(rollout("zz-codex-a")),
                         "zz-codex-a")
        self.assertEqual(run_model.from_lines(rollout("zz-codex-a",
                                                      "zz-codex-b")),
                         "zz-codex-b")
        # Only the parent's history so far: its model (a sub-agent on
        # inherit runs on it); re-read at finish.
        self.assertEqual(run_model.from_lines(rollout(tokens=False)),
                         "zz-parent-1")

    def test_claude_code_assistant_lines(self):
        lines = [line({"type": "user", "message": {"content": "hi"}}),
                 line({"type": "assistant", "message": {
                     "model": "zz-claude-q", "content": []}}),
                 line({"type": "assistant", "message": {
                     "model": "<synthetic>", "content": []}})]
        self.assertEqual(run_model.from_lines(lines), "zz-claude-q")

    def test_archived_copy_keeps_the_codex_model(self):
        lines = [line({"type": "pm-transcript", "v": 1}),
                 line({"type": "pm-item", "item": {
                     "kind": "system", "text": "x", "usage": {
                         "input_tokens": 5, "cached_input_tokens": 0,
                         "output_tokens": 1, "model": "zz-codex-c"}}})]
        self.assertEqual(run_model.from_lines(lines), "zz-codex-c")

    def test_nothing_or_bad_names(self):
        self.assertIsNone(run_model.from_lines([
            line({"type": "turn.completed", "usage": {"input_tokens": 3}}),
            b"plain text\n", b"{not json\n"]))
        for bad in ("", "has space", "x" * 200, "<synthetic>", 42,
                    "sk-ant-api03-" + "A" * 40):
            with self.subTest(bad=bad):
                self.assertIsNone(run_model.from_lines([line({
                    "type": "turn_context", "payload": {"model": bad}})]))
        self.assertIsNone(run_model.used_model(None))
        self.assertIsNone(run_model.used_model(
            os.path.join(self.tmp, "missing.jsonl")))


class SessionModelChoiceTest(StoreCase):
    def setUp(self):
        super().setUp()
        # Programs are looked up on PATH only (routing.launch_plan): a
        # folder with a fake claude and codex that nothing runs.
        from tests.test_route_launch import fake_bin
        self.bins = fake_bin(os.path.join(self.tmp, "bin"), "claude",
                             "codex")
        env = {k: v for k, v in os.environ.items()
               if k not in ("PM_CLAUDE_BIN", "PM_CODEX_BIN")}
        env["PATH"] = self.bins
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def test_host_choice_says_session_model(self):
        ctx = routing.load(self.conn, "p")
        c = routing.host_choice(ctx, "opus", "opus", "codex")
        self.assertEqual((c["available"], c["session_model"],
                          c["fallback_model"], c["worker_launch"]),
                         (False, True, "inherit", False))
        self.assertEqual(c["text"], "opus is not available in this host: run "
                         "it with pm worker launch --runner claude; as a "
                         "sub-agent the task would run on the session's own "
                         "model (subagent model inherit)")
        os.environ["PATH"] = os.path.join(self.tmp, "empty")
        ctx = routing.load(self.conn, "p")
        c = routing.host_choice(ctx, "opus", "opus", "codex")
        self.assertTrue(c["session_model"])
        self.assertEqual(c["text"], "opus is not available in this host and "
                         "can't start here (the claude program is not on "
                         "PATH): the task stays ready; a sub-agent would run "
                         "on the session's own model (subagent model "
                         "inherit), only if the user says so")
        os.environ["PATH"] = self.bins
        model_registry.add(self.conn, "zz-cli", provider="openai",
                           model_id="zz-cli-1")
        ctx = routing.load(self.conn, "p")
        c = routing.host_choice(ctx, "zz-cli", "zz-cli", "codex")
        self.assertTrue(c["worker_launch"])
        self.assertTrue(c["session_model"])
        self.assertEqual(c["text"], "zz-cli is not available in this host: "
                         "run it with pm worker launch (runner codex); as a "
                         "sub-agent the task would run on the session's own "
                         "model (subagent model inherit)")
        c = routing.host_choice(ctx, "opus", "opus", "claude-code")
        self.assertTrue(c["available"])


class CodexRunRecordTest(CLICase):
    def codex(self):
        p = mock.patch.dict(os.environ, {"CODEX_THREAD_ID": CODEX_ID})
        p.start()
        self.addCleanup(p.stop)
        self.pm("pm", "claim")

    def write(self, name, lines):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.writelines(lines)
        return path

    def test_route_text_in_codex(self):
        # The line follows the launch plan: Opus under a Codex PM is
        # launched with --runner claude when a claude program is on PATH
        # (a fake nothing runs), else the task stays ready.
        from tests.test_route_launch import fake_bin
        self.codex()
        env = {k: v for k, v in os.environ.items()
               if k not in ("PM_CLAUDE_BIN", "PM_CODEX_BIN")}
        env["PATH"] = fake_bin(os.path.join(self.tmp, "bin"), "claude")
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        text = self.pm("route", "tweak")
        self.assertIn("codex (this host): opus is not available in this "
                      "host: run it with pm worker launch --runner claude; as "
                      "a sub-agent the task would run on the session's own "
                      "model (subagent model inherit)", text)
        self.assertIn("launch: pm worker launch --runner claude: pm worker "
                      "launch tweak --runner claude --brief <file> --json",
                      text)
        self.assertNotIn("the task runs as a sub-agent", text)
        r = self.pj("route", "tweak")
        self.assertTrue(r["hosts"]["codex"]["session_model"])
        self.assertEqual(r["launch"]["how"], "worker_launch")
        os.environ["PATH"] = os.path.join(self.tmp, "empty")
        text = self.pm("route", "tweak")
        self.assertIn("codex (this host): opus is not available in this "
                      "host and can't start here (the claude program is not "
                      "on PATH): the task stays ready", text)
        self.assertIn("launch: can't start: the claude program is not on "
                      "PATH", text)

    def test_codex_run_records_inherit_then_the_model_that_ran(self):
        self.codex()
        out = self.pm("run", "start", "tweak")
        self.assertIn("started run #1 on tweak (model inherit; routed to "
                      "opus, project default)", out)
        self.assertIn("opus is not available in codex: this run is on the "
                      "session's own model (inherit); pm records the model "
                      "its transcript names (pm run attach)", out)
        r = self.pj("run", "list", "tweak")["runs"][0]
        self.assertEqual((r["model"], r["routed_model"], r["model_used"],
                          r["note"]),
                         ("inherit", "opus", None, "routed to opus, not "
                          "available in codex: runs on the session's own "
                          "model"))
        # Attached while only the parent's history is written...
        path = self.write("rollout-sub.jsonl", rollout(tokens=False))
        out = self.pj("run", "attach", "tweak", "--transcript", path)
        self.assertEqual(out["model_used"], "zz-parent-1")
        # ... and archived at finish, once the sub-agent ran its turns.
        self.write("rollout-sub.jsonl", rollout("zz-codex-a"))
        out = self.pm("run", "finish", "tweak", "--outcome", "ok")
        self.assertIn("ran on: zz-codex-a (named by the transcript)", out)
        r = self.pj("run", "list", "tweak")["runs"][0]
        self.assertEqual((r["model"], r["model_used"]),
                         ("inherit", "zz-codex-a"))
        self.assertIn("model: inherit  ran on: zz-codex-a",
                      self.pm("run", "list", "tweak"))
        t = self.pj("run", "transcript", "tweak")
        self.assertEqual(t["run"]["model_used"], "zz-codex-a")

    def test_an_explicit_model_is_kept(self):
        self.codex()
        out = self.pj("run", "start", "tweak", "--model", "sonnet",
                     "--note", "mine")
        self.assertEqual((out["model"], out["note"]), ("sonnet", "mine"))
        self.assertNotIn("not available in codex",
                         self.pm("run", "start", "fix-login", "--model",
                                 "inherit"))

    def test_a_codex_alias_runs_the_routed_model(self):
        self.codex()
        self.pm("model", "update", "opus", "--host-alias",
                "codex=zz-codex-alias")
        out = self.pm("run", "start", "tweak")
        self.assertIn("started run #1 on tweak (model opus, project "
                      "default)", out)
        self.assertNotIn("session's own model", out)

    def test_no_host_records_the_routed_model(self):
        out = self.pj("run", "start", "tweak")
        self.assertEqual((out["model"], out["note"]), ("opus", None))
        path = self.write("claude.jsonl", [line({
            "type": "assistant", "message": {"model": "zz-claude-q"}})])
        out = self.pm("run", "attach", "tweak", "--transcript", path)
        self.assertIn("ran on: zz-claude-q", out)
        self.assertIn("model: opus  ran on: zz-claude-q",
                      self.pm("run", "list", "tweak"))

    def test_a_file_naming_no_model_records_none(self):
        self.pm("run", "start", "tweak", "--model", "inherit")
        path = self.write("exec.jsonl", [line({
            "type": "turn.completed", "usage": {"input_tokens": 9,
                                                "output_tokens": 1}})])
        out = self.pj("run", "attach", "tweak", "--transcript", path)
        self.assertIsNone(out["model_used"])
        self.pm("run", "finish", "tweak", "--outcome", "ok")
        r = self.pj("run", "list", "tweak")["runs"][0]
        self.assertIsNone(r["model_used"])
        self.assertNotIn("ran on", self.pm("run", "list", "tweak"))


class TrialReportRanOnTest(StoreCase):
    def test_step_7_names_the_model_that_ran(self):
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.path.insert(0, os.path.join(root, "scripts"))
        try:
            import host_trial_report as report
        finally:
            sys.path.remove(os.path.join(root, "scripts"))
        evs = [{"kind": "run_start", "task_id": 1, "ts": "t0",
                "host_session": "codex:x",
                "d": {"run": 1, "model": "inherit", "routed_model": "opus"}},
               {"kind": "run_transcript", "task_id": 1, "ts": "t1",
                "d": {"run": 1, "transcript": "/x",
                      "model_used": "zz-codex-a"}}]
        runs = report.pair_runs(evs)
        self.assertEqual(runs[0]["model_used"], "zz-codex-a")
        runs[0]["slug"] = "top-words"
        text = report.o_subagents({"runs": runs}, "codex")
        self.assertIn("1 run(s) on inherit (ran on zz-codex-a, named by the "
                      "transcripts), started by Codex; not on the routed "
                      "model: top-words", text)
