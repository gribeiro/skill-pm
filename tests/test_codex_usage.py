"""Token counts and cost of Codex runs (pmtool/run_usage.py; the Codex
reader in pmtool/transcript_codex.py, ``pm run transcript``, ``pm worker
ps`` and step 11 of scripts/host_trial_report.py).

The fixtures are synthetic: they have the shape of a Codex session file
(``tests/fixtures/transcripts/codex-rollout-usage.jsonl``, a sub-agent's
thread with its parent's ``session_meta`` copied in) and of a ``codex
exec --json`` log (``codex-exec-usage.jsonl``), with invented values and
an invented model name. No real session is read and no Codex is run; the
prices are invented too (pm ships none)."""

import io
import json
import os
import shutil
import sqlite3
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

from pmtool import cli, db, model_registry, run_usage, transcripts
from tests.test_codex_transcripts import THREAD, CodexCase
from tests.test_worker_runtime import WorkerCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "transcripts")
ROLLOUT = os.path.join(FIXTURES, "codex-rollout-usage.jsonl")
EXEC_LOG = os.path.join(FIXTURES, "codex-exec-usage.jsonl")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import host_trial_report as report  # noqa: E402

MODEL = "gpt-test-codex"
PRICE = {"input": 2.0, "cached_input": 0.5, "output": 10.0}
# 5,000 fresh input at $2, 15,000 cached at $0.5, 1,000 output at $10
# (per million tokens).
ROLLOUT_USD = round((5000 * 2.0 + 15000 * 0.5 + 1000 * 10.0) / 1e6, 6)
UNKNOWN = ("Used 20,000 input tokens (15,000 cached), 1,000 output "
           "tokens; cost not known for gpt-test-codex")


def lines(path):
    with open(path) as f:
        return [json.loads(x) for x in f if x.strip()]


class CodexUsageScanTest(CodexCase):
    def copy(self, src):
        dest = os.path.join(self.tmp, os.path.basename(src))
        shutil.copy(src, dest)
        return dest

    def test_a_session_file_gives_its_thread_total_and_model(self):
        got = run_usage.scan(self.copy(ROLLOUT))
        self.assertEqual(got, {"input_tokens": 20000,
                               "cached_input_tokens": 15000,
                               "output_tokens": 1000, "model": MODEL})

    def test_an_exec_log_sums_its_turns_and_names_no_model(self):
        got = run_usage.scan(self.copy(EXEC_LOG))
        self.assertEqual(got, {"input_tokens": 8000,
                               "cached_input_tokens": 5000,
                               "output_tokens": 300, "model": None})

    def test_no_counts_no_usage(self):
        path = os.path.join(self.tmp, "plain.jsonl")
        with open(path, "w") as f:
            f.write('{"type": "turn.completed"}\nhello\n')
        self.assertIsNone(run_usage.scan(path))
        self.assertIsNone(run_usage.scan(os.path.join(self.tmp, "gone")))

    def test_cost_not_known_without_a_price(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        d = run_usage.describe(conn, run_usage.scan(self.copy(ROLLOUT)))
        self.assertIsNone(d["cost_usd"])
        self.assertEqual(d["text"], UNKNOWN)
        d = run_usage.describe(conn, {"input_tokens": 1,
                                      "cached_input_tokens": 0,
                                      "output_tokens": 0, "model": None})
        self.assertEqual(d["text"], "Used 1 input tokens (0 cached), 0 "
                         "output tokens; cost not known (the model is not "
                         "recorded)")

    def test_the_registry_price_gives_the_cost(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        usage = run_usage.scan(self.copy(ROLLOUT))
        # Found by the model's Codex name, its model id or its name.
        for name, extra in (("by-alias", {"model_id": "other", "options": {
                "host_alias": {"codex": MODEL}, "price": PRICE}}),
                            ("by-id", {"model_id": MODEL,
                                       "options": {"price": PRICE}}),
                            (MODEL, {"model_id": "x",
                                     "options": {"price": PRICE}})):
            model_registry.add(conn, name, provider="openai", **extra)
            d = run_usage.describe(conn, usage)
            self.assertEqual(d["cost_usd"], ROLLOUT_USD, name)
            self.assertEqual(d["text"], "Used 20,000 input tokens (15,000"
                             " cached), 1,000 output tokens; cost $0.0275 "
                             "at the registry's price for gpt-test-codex")
            model_registry.remove(conn, name)
        # A registered model with no price: still not known.
        model_registry.add(conn, "noprice", provider="openai",
                           model_id=MODEL)
        self.assertIsNone(run_usage.describe(conn, usage)["cost_usd"])
        # cached_input defaults to the input price.
        self.assertEqual(run_usage.cost(usage, {"input": 1, "output": 0}),
                         0.02)

    def test_a_bad_price_is_refused(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        for bad in ("cheap", {"input": 1}, {"input": -1, "output": 1},
                    {"input": True, "output": 1},
                    {"input": 1, "output": 1, "per": "hour"}):
            with self.assertRaises(ValueError, msg=bad):
                model_registry.add(conn, "m", provider="openai",
                                   model_id="x", options={"price": bad})
        m = model_registry.add(conn, "m", provider="openai", model_id="x",
                               options={"price": {"input": 1, "output": 3}})
        self.assertEqual(m["options"]["price"], {"input": 1, "output": 3})


class CodexUsageTranscriptTest(CodexCase):
    """``pm run transcript`` of a run whose Codex sub-agent attached its
    own session file."""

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
        self.path = self.write_rollout(lines=lines(ROLLOUT))
        self.assertEqual(self.pm("run", "start", "api")[0], 0)
        code, _, err = self.pm("run", "attach", "api", "--codex-thread",
                               THREAD)
        self.assertEqual(code, 0, err)

    def usage_items(self):
        code, out, err = self.pm("--json", "run", "transcript", "api")
        self.assertEqual(code, 0, err)
        return [it for it in json.loads(out)["items"] if it.get("usage")]

    def test_tokens_shown_and_cost_not_known(self):
        got = self.usage_items()
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["kind"], "system")
        self.assertEqual(got[0]["text"], UNKNOWN)
        self.assertIsNone(got[0]["usage"]["cost_usd"])
        code, out, _ = self.pm("run", "transcript", "api")
        self.assertIn(UNKNOWN, out)
        # The usage lines themselves are not shown as raw output.
        self.assertNotIn("token_usage_record", out)
        self.assertNotIn("total_token_usage", out)

    def test_a_price_set_later_gives_the_cost_and_survives_the_archive(self):
        conn = db.connect()
        model_registry.add(conn, "codex-test", provider="openai",
                           model_id=MODEL, options={"price": PRICE})
        conn.close()
        got = self.usage_items()
        self.assertEqual(got[0]["usage"]["cost_usd"], ROLLOUT_USD)
        self.assertIn("cost $0.0275 at the registry's price for gpt-test-codex",
                      got[0]["text"])
        # Finishing the run keeps a copy; the copy still has the counts.
        code, _, err = self.pm("run", "finish", "api", "--outcome", "ok")
        self.assertEqual(code, 0, err)
        os.unlink(self.path)
        got = self.usage_items()
        self.assertEqual(got[0]["usage"]["input_tokens"], 20000)
        self.assertEqual(got[0]["usage"]["cost_usd"], ROLLOUT_USD)

    def test_an_exec_log_turn_shows_its_tokens(self):
        transcripts._INDEX.clear()
        dest = os.path.join(self.tmp, "exec.jsonl")
        shutil.copy(EXEC_LOG, dest)
        page = transcripts.read(dest, final=True)
        got = [it for it in page["items"] if it.get("usage")]
        self.assertEqual([it["usage"]["input_tokens"] for it in got],
                         [5000, 3000])
        self.assertTrue(got[0]["text"].startswith(
            "Used 5,000 input tokens (4,000 cached), 200 output tokens;"
            " cost not known"), got[0]["text"])


FAKE_EXEC = r'''#!%(python)s
import json, sys
sys.stdin.read()
print(json.dumps({"type": "turn.completed", "usage": {
    "input_tokens": 8000, "cached_input_tokens": 5000,
    "output_tokens": 300}}), flush=True)
'''


class CodexUsageWorkerPsTest(WorkerCase):
    """``pm worker ps`` of a run on the codex runner (a fake codex exec
    that prints one turn.completed)."""

    def setUp(self):
        super().setUp()
        fake = os.path.join(self.tmp, "bin", "fake-exec")
        with open(fake, "w") as f:
            f.write(FAKE_EXEC % {"python": sys.executable})
        os.chmod(fake, 0o755)
        os.environ["PM_CODEX_BIN"] = fake
        os.environ["CODEX_API_KEY"] = "test-not-a-key"
        self.pm("model", "add", "cx", "--provider", "openai", "--model-id",
                MODEL, "--runner", "codex", "--api-key-env", "CODEX_API_KEY")

    def test_tokens_and_cost_in_worker_ps(self):
        self.launch("--model", "cx")
        row = self.wait_ended()
        self.assertEqual(row["runner"], "codex")
        self.assertIsNone(row["cost_usd"])
        self.assertEqual(row["tokens"]["input_tokens"], 8000)
        text = self.pm("worker", "ps")
        self.assertIn("Used 8,000 input tokens (5,000 cached), 300 output"
                      " tokens; cost not known for cx", text)
        self.pm("model", "update", "cx", "--option",
                "price=" + json.dumps(PRICE))
        row = self.row()
        self.assertEqual(row["cost_usd"], round(
            (3000 * 2.0 + 5000 * 0.5 + 300 * 10.0) / 1e6, 6))
        self.assertIn("cost $0.0115 at the registry's price for cx",
                      self.pm("worker", "ps"))


class CodexUsageTrialReportTest(unittest.TestCase):
    """Step 11 of the host trial report on a Codex run's session file."""

    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.db = os.path.join(self.tmp, "pm.db")
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE models (name TEXT, model_id TEXT,"
                     " options TEXT)")
        conn.commit()
        conn.close()

    def facts(self, *paths, model="inherit"):
        return {"trial": {"pm_db": self.db},
                "runs": [{"transcript": p, "archive": None, "model": model}
                         for p in paths]}

    def test_tokens_without_a_price(self):
        res = report.o_cost(self.facts(ROLLOUT, ROLLOUT), "codex")
        self.assertEqual(res, "works with limits: tokens recorded, cost not "
                              "known for gpt-test-codex")

    def test_tokens_with_a_price(self):
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO models VALUES (?, ?, ?)", (
            "cx", "x", json.dumps({"host_alias": {"codex": MODEL},
                                   "price": PRICE})))
        conn.commit()
        conn.close()
        res = report.o_cost(self.facts(ROLLOUT), "codex")
        self.assertEqual(res, "works: a cost for all 1 runs (1 from tokens "
                              "and the model registry's price)")

    def test_an_exec_log_uses_the_run_model(self):
        res = report.o_cost(self.facts(EXEC_LOG, model="cx"), "codex")
        self.assertEqual(res, "works with limits: tokens recorded, cost not "
                              "known for cx")

    def test_nothing_recorded(self):
        path = os.path.join(self.tmp, "x.jsonl")
        with open(path, "w") as f:
            f.write('{"type": "turn.completed"}\n')
        res = report.o_cost(self.facts(path), "codex")
        self.assertEqual(res, "does not work: none of the 1 transcripts "
                              "carries a cost or token counts")


if __name__ == "__main__":
    unittest.main()
