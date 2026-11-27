"""Secrets in what agents write to the task store are masked before they
are stored (pmtool/text_mask.py): a distinctive key planted through every
path is found nowhere in API responses, ``pm`` output, events or the DB.
The user's own board text is stored as typed, with a warning first.
Ordinary task text (env-var docs, SHAs, UUIDs, hashes, real task
details) is not touched. ``pm doctor secrets`` finds and fixes old data.
"""
import inspect
import io
import importlib
import json
import os
import threading
import unittest
from unittest import mock

from pmtool import db, models, server, text_mask, transcript_mask
from tests import board_files
from tests.test_cli import CLITestCase

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "fixtures", "task_text_sample.json")

B64 = ("MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj",
       "MzEfYyjiWA4R4/M2bS1GB4t7NXp98C3SC6dVMvDuictGeurT8jNbvJZHtCSuYEvu",
       "NMoSfm76oqFvAp8Gy0iz5sxjZmSnXyCdPEovGhLa0VzMaQ8s+CLOyS56YyCFGeJZ")
MODEL_KEY = "zq9-MODELKEY-PLANTMK-4f8a1c2e9b7d6035"


def planted(n):
    """A distinctive secret of one of the kinds, and its marker (a part
    that survives only if the secret does)."""
    mark = "PLANT%02dX" % n
    kinds = [
        "sk-ant-api03-%sAbCdEfGhIjKlMnOp" % mark,
        "ghp_%sabcdefghijklmnopqrstuvwxyz0123" % mark,
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIi%sfQ.c2lnbmF0dXJl" % mark,
        "-----BEGIN OPENSSH PRIVATE KEY-----\nb3Blbn%sNzaC1rZXktdjEAAAAA"
        "\n-----END OPENSSH PRIVATE KEY-----" % mark,
        "\n".join((B64[0], B64[1][:20] + mark + B64[1][29:], B64[2])),
        "Authorization: Bearer %s0123456789abcdef" % mark,
        "key " + MODEL_KEY,
    ]
    if n % len(kinds) == 6:     # the stored model key: one value
        mark = "MODELKEY-PLANTMK"
    return kinds[n % len(kinds)], mark


class Planted(CLITestCase):
    """Plant a key through each agent path (``pm`` as an agent runs it)."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"PM_AGENT": "1",
                                           "PM_TEST_MODEL_KEY": MODEL_KEY,
                                           "PM_HOME": os.path.join(
                                               self.tmp, "home")})
        env.start()
        self.addCleanup(env.stop)
        transcript_mask._keys_cache.clear()
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.n = 0
        self.marks = {}     # marker -> the path it was planted through
        self.outputs = []   # every pm output (stdout and stderr)
        conn = db.connect()
        db.upsert_project(conn, "demo")
        models.add_model(conn, "planted", "openai", model_id="gpt-x",
                         api_key_env="PM_TEST_MODEL_KEY")
        conn.close()
        transcript_mask._keys_cache.clear()  # model_keys caches for 30 s

    def key(self, path):
        secret, mark = planted(self.n)
        self.n += 1
        self.marks.setdefault(mark, []).append(path)
        return secret

    def pm(self, *argv):
        rc, out, err = self.run_pm(*self.P, *argv)
        self.assertEqual(rc, 0, "pm %s failed: %s" % (argv, err))
        self.outputs.append(out + err)
        return out

    def pmj(self, *argv):
        return json.loads(self.pm("--json", *argv))

    def plant_everything(self):
        k = self.key
        self.pm("task", "add", "leak", "Title " + k("pm task add --title"),
                "--detail", "Detail:\n" + k("pm task add --detail"))
        self.pm("task", "update", "leak", "--title",
                "New " + k("pm task update --title"),
                "--detail", "See " + k("pm task update --detail"),
                "--notes", k("pm task update --notes"))
        self.pm("task", "update", "leak", "--append-notes",
                k("pm task update --append-notes"))
        # A squad escalation: blocked, owner pm, a note for the supervisor.
        self.pm("task", "move", "leak", "blocked", "--owner", "pm",
                "--note", "Escalation: " + k("pm task move --note"))
        c = self.pmj("comment", "add", "leak", "--author", "worker",
                     k("pm comment add --author worker"))
        self.pm("comment", "edit", str(c["id"]), k("pm comment edit"))
        self.pm("comment", "add", "leak", k("pm comment add --author pm"))
        self.pm("sprint", "add", "S1", "--goal", k("pm sprint add --goal"))
        self.pm("sprint", "start", "S1")
        self.pm("sprint", "update", "--health", "at-risk", "--text",
                k("pm sprint update --text"))
        t1 = self.pmj("triage", "add", "Found " + k("pm triage add title"),
                      "--detail", k("pm triage add --detail"),
                      "--source", "worker")
        self.pm("triage", "decline", str(t1["id"]), "--reason",
                k("pm triage decline --reason"))
        t2 = self.pmj("triage", "add", "Second", "--detail", "plain")
        self.pm("triage", "accept", str(t2["id"]), "--slug", "acc",
                "--title", "Accepted " + k("pm triage accept --title"))
        t3 = self.pmj("triage", "add", "Third", "--detail",
                      k("pm triage duplicate (detail to comment)"))
        self.pm("triage", "duplicate", str(t3["id"]), "acc")
        self.pm("task", "add", "runme", "Run me")
        self.pm("run", "start", "runme", "--note", k("pm run start --note"))
        self.pm("run", "finish", "runme", "--outcome", "failed",
                "--verdict", k("pm run finish --verdict"))
        self.pm("squad", "add", "sq", "--goal", k("pm squad add --goal"))
        self.pm("project", "set", "--goal", k("pm project set --goal"),
                "--conventions", k("pm project set --conventions"))
        # The request assistant: the request (filed by an agent), the PM's
        # reply, the assistant's questions and its result.
        r = self.pmj("request", "add", k("pm request add (by an agent)"),
                     "--no-assistant")["request"]["id"]
        self.pm("request", "reply", str(r), k("pm request reply"))
        q = {"header": "Scope", "question": "Which? " + k(
            "pm request ask question"), "multi_select": False,
             "options": [{"label": "A", "description": k(
                 "pm request ask option")}, {"label": "B",
                                             "description": "b"}]}
        self.pm("request", "ask", str(r), "--data",
                json.dumps({"questions": [q]}))
        self.pm("task", "add", "filed", "Filed " + k(
            "assistant files a task (pm task add)"), "--label", "from-user")
        self.pm("request", "result", str(r), "--data", json.dumps({
            "understood": "You want " + k("pm request result understood"),
            "answer": "Answer:\n" + k("pm request result answer"),
            "instructions": ["Do " + k("pm request result instructions")],
            "assumptions": [k("pm request result assumptions")],
            "tasks": ["filed"]}))
        return r

    def read_everything(self, rid):
        for argv in (("task", "show", "leak"), ("task", "show", "acc"),
                     ("task", "show", "runme"), ("task", "list"),
                     ("log", "--limit", "500"), ("comment", "list"),
                     ("triage", "list", "--status", "all"),
                     ("triage", "show", "1"), ("request", "show", str(rid)),
                     ("request", "list"), ("sprint", "updates"),
                     ("sprint", "show", "S1"), ("squad", "list"),
                     ("project", "show"), ("run", "list", "runme"),
                     ("status",)):
            self.pm(*argv)
            self.pm("--json", *argv)

    def assert_nowhere(self, text, where):
        for mark, paths in self.marks.items():
            self.assertNotIn(mark, text, "the key planted through %s is in "
                             "%s" % (" or ".join(paths), where))

    def db_dump(self):
        conn = db.connect()
        try:
            return "\n".join(conn.iterdump())
        finally:
            conn.close()

    def api_texts(self, rid):
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        try:
            import http.client
            out = []
            paths = ["/api/projects", "/api/projects/demo",
                     "/api/events?project=demo&limit=1000",
                     "/api/sprints?project=demo", "/api/squads?project=demo",
                     "/api/squads/demo/sq", "/api/tasks?project=demo",
                     "/api/comments/demo", "/api/inbox?project=demo",
                     "/api/requests?project=demo",
                     "/api/requests/demo/%d" % rid,
                     "/api/sprint-updates/demo",
                     "/api/sprint-updates/demo/S1", "/api/triage/demo",
                     "/api/triage/demo?status=all", "/api/stats?project=demo"]
            for slug in ("leak", "acc", "runme", "filed"):
                paths += ["/api/tasks/demo/%s?events=500" % slug,
                          "/api/comments/demo/%s" % slug]
            paths += ["/api/triage/demo/%d" % i for i in (1, 2, 3)]
            for p in paths:
                c = http.client.HTTPConnection("127.0.0.1", srv.port,
                                               timeout=10)
                c.request("GET", p, headers={"Host": "127.0.0.1:%d"
                                             % srv.port})
                r = c.getresponse()
                body = r.read().decode()
                c.close()
                self.assertEqual(r.status, 200, (p, body[:300]))
                out.append((p, body))
            return out
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(5)


class TestAgentPaths(Planted):
    def test_planted_keys_are_found_nowhere(self):
        rid = self.plant_everything()
        self.read_everything(rid)
        self.assertGreaterEqual(sum(map(len, self.marks.values())), 30)
        for i, out in enumerate(self.outputs):
            self.assert_nowhere(out, "pm output #%d" % i)
        dump = self.db_dump()
        self.assert_nowhere(dump, "the DB dump (rows and events)")
        for path, body in self.api_texts(rid):
            self.assert_nowhere(body, "GET " + path)
        # It was masked, not dropped: the text around it is kept.
        conn = db.connect()
        t = db.get_task(conn, "demo", "leak")
        self.assertTrue(t["title"].startswith("New [masked]"), t["title"])
        self.assertIn("Escalation: key [masked]", t["notes"])
        self.assertIn("[masked]", dump)
        # The assistant's messages are still valid JSON.
        from pmtool import requests_store as rs
        for m in rs.list_messages(conn, "demo", rid):
            if m["author"] == "assistant":
                json.loads(m["body"])
        conn.close()

    def test_each_kind_alone(self):
        for n in range(7):
            secret, mark = planted(n)
            with self.subTest(n=n):
                self.assertNotIn(mark, text_mask.mask_text(
                    "before\n" + secret + "\nafter", (MODEL_KEY,)))
                self.assertTrue(text_mask.kinds(secret, (MODEL_KEY,)))


class TestUserText(Planted):
    """The user's own text: stored as typed, with a warning first."""

    def test_board_text_is_kept_and_warned_about(self):
        self.pm("task", "add", "mine", "Mine")
        secret, mark = planted(0)
        srv = server.BoardServer("127.0.0.1", 0)
        srv.quiet = True
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(),
                                 t.join(5)))
        import http.client

        def post(path, body):
            c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
            c.request("POST", path, json.dumps(body), {
                "Host": "127.0.0.1:%d" % srv.port,
                "X-PM-Token": srv.write_token,
                "Content-Type": "application/json"})
            r = c.getresponse()
            data = json.loads(r.read() or b"{}")
            c.close()
            return r.status, data

        st, out = post("/api/secret-check", {"text": "use " + secret})
        self.assertEqual(st, 200)
        self.assertEqual(out["kinds"], ["API key"])
        self.assertEqual(out["warning"], text_mask.WARNING % "API key")
        st, out = post("/api/secret-check",
                       {"text": "PM_DB=/tmp/x CHECK_JOBS=4 scripts/check.sh"})
        self.assertEqual(out, {"kinds": [], "warning": None})
        st, _ = post("/api/secret-check", {"text": 3})
        self.assertEqual(st, 400)
        st, c = post("/api/comments/demo/mine", {"body": "mine: " + secret})
        self.assertEqual(st, 201)
        self.assertIn(mark, c["body"])
        # ... but not in its event (events are history: always masked).
        conn = db.connect()
        ev = db.list_events(conn, "demo", limit=5)
        conn.close()
        self.assertNotIn(mark, json.dumps(ev))

    def test_cli_writer(self):
        class TTY(io.StringIO):
            def isatty(self):
                return True
        tty, pipe = TTY(), io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PM_AGENT", None)
            os.environ.pop("CLAUDECODE", None)
            os.environ.pop("ANTIGRAVITY_AGENT", None)
            os.environ.pop("CODEX_THREAD_ID", None)
            self.assertEqual(text_mask.cli_writer(None, tty), text_mask.USER)
            self.assertEqual(text_mask.cli_writer("you", tty),
                             text_mask.USER)
            self.assertEqual(text_mask.cli_writer("pm", tty),
                             text_mask.AGENT)
            self.assertEqual(text_mask.cli_writer(None, pipe),
                             text_mask.AGENT)
            for marker in ("CLAUDECODE", "CODEX_THREAD_ID"):
                with mock.patch.dict(os.environ, {marker: "1"}):
                    self.assertEqual(text_mask.cli_writer(None, tty), text_mask.AGENT)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            text_mask.cli_warn(text_mask.USER, "x " + planted(1)[0])
            text_mask.cli_warn(text_mask.AGENT, "x " + planted(1)[0])
            text_mask.cli_warn(text_mask.USER, "plain")
        self.assertEqual(err.getvalue(), "warning: " + text_mask.WARNING
                         % "GitHub token" + "\n")


class TestNotOverMasked(unittest.TestCase):
    ORDINARY = [
        "Run with PM_DB=/tmp/x CHECK_JOBS=4 scripts/check.sh",
        "export API_KEY=$ANTHROPIC_API_KEY; TOKEN=${GH_TOKEN}",
        "PM_SECRETS=file stores keys in a 0600 file",
        "merged 761a51f and 2506720; full sha "
        "973c47a1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7",
        "session 3f2b8c1e-9d4a-4e6b-8f7c-1a2b3c4d5e6f",
        "sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "fixture: aGVsbG8gd29ybGQgdGhpcyBpcyBhIHRlc3QgZml4dHVyZSBzdHJpbmc=",
        "Authorization: header is checked; Bearer <token> goes there",
        "x-api-key: $ANTHROPIC_API_KEY",
        '{"key": "theme", "value": "dark"}',
        "api_key: none\npassword: <yours>",
        "keys start with sk-ant-api03- and the board shows sk-…abcd",
        "ask-the-pm-assistant, risk-assessment-for-merges, task-sk-board",
        "-----BEGIN CERTIFICATE-----\n" + "\n".join(B64) +
        "\n-----END CERTIFICATE-----",
        "\n".join("%040x" % (i * 7919) for i in range(1, 6)),
        "\n".join(("a" * 64, "b" * 64, "c" * 64)),
        "Documented the -----END PRIVATE KEY----- marker in prose.",
    ]

    def test_ordinary_text(self):
        for t in self.ORDINARY:
            with self.subTest(text=t[:40]):
                self.assertEqual(text_mask.mask_text(t), t)
                self.assertEqual(text_mask.kinds(t), [])

    def test_real_task_details(self):
        with open(SAMPLE) as f:
            sample = json.load(f)["texts"]
        self.assertGreaterEqual(len(sample), 30)
        changed = [s["task"] for s in sample
                   if text_mask.mask_text(s["text"]) != s["text"]]
        self.assertEqual(changed, [])

    def test_key_block_without_begin(self):
        tail = "\n".join(B64) + "\n"
        self.assertEqual(text_mask.mask_text("tail -3 key.pem:\n" + tail),
                         "tail -3 key.pem:\n[masked]\n")
        end = B64[2] + "\nabc==\n-----END PRIVATE KEY-----\nok"
        self.assertEqual(text_mask.mask_text(end), "[masked]\nok")
        # The transcripts' masker has the same rule.
        self.assertEqual(transcript_mask.mask("x\n" + tail), "x\n[masked]\n")


class TestRegistry(unittest.TestCase):
    """Every public function that writes rows or events in the masked
    modules says how it masks (text_mask.WRITERS)."""

    WRITES = ("INSERT", "UPDATE ", "DELETE FROM", "_log(", "log_event(",
              ".add_task(", ".add_comment(")

    def test_every_writer_is_declared(self):
        missing, stale, no_arg = [], [], []
        for name in text_mask.MODULES:
            mod = importlib.import_module(name)
            for fname, fn in inspect.getmembers(mod, inspect.isfunction):
                if fname.startswith("_") or fn.__module__ != name:
                    continue
                src = inspect.getsource(fn)
                key = "%s.%s" % (name, fname)
                if any(w in src for w in self.WRITES) and \
                        key not in text_mask.WRITERS:
                    missing.append(key)
                how = text_mask.WRITERS.get(key, "")
                if "(writer" in how and "writer" not in \
                        inspect.signature(fn).parameters:
                    no_arg.append(key)
        for key in text_mask.WRITERS:
            mod, fname = key.rsplit(".", 1)
            if not hasattr(importlib.import_module(mod), fname):
                stale.append(key)
        self.assertEqual(missing, [], "add these to text_mask.WRITERS: say "
                         "how each masks its free text")
        self.assertEqual(stale, [])
        self.assertEqual(no_arg, [])


class TestDoctor(CLITestCase):
    def test_report_then_fix(self):
        conn = db.connect()
        db.upsert_project(conn, "demo")
        secret, mark = planted(3)
        db.add_task(conn, "demo", "old", "Old", detail="key:\n" + secret,
                    writer=text_mask.USER)
        db.add_task(conn, "demo", "fine", "Fine", detail="PM_DB=/tmp/x")
        # An event written before events were masked.
        conn.execute("INSERT INTO events (ts, project, task_id, kind, data)"
                     " VALUES ('2026-01-01T00:00:00Z', 'demo', NULL, 'note',"
                     " ?)", (json.dumps({"text": planted(0)[0]}),))
        conn.commit()
        conn.close()
        rc, out, err = self.run_pm("doctor", "secrets")
        self.assertEqual(rc, 1, err)
        self.assertNotIn(mark, out)
        self.assertNotIn(planted(0)[1], out)
        self.assertIn("tasks #1 (demo) detail: private key", out)
        self.assertIn("events #", out)
        self.assertIn("pm doctor secrets --fix", out)
        data = json.loads(self.run_pm("--json", "doctor", "secrets")[1])
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["kinds"], {"API key": 1, "private key": 1})
        rc, out, err = self.run_pm("doctor", "secrets", "--fix")
        self.assertEqual(rc, 0, err)
        self.assertIn("masked 2; backup", out)
        backup = out.rsplit(": ", 1)[1].strip()
        self.assertTrue(os.path.exists(backup))
        conn = db.connect()
        self.assertEqual(db.get_task(conn, "demo", "old")["detail"],
                         "key:\n[masked]")
        self.assertEqual(db.get_task(conn, "demo", "fine")["detail"],
                         "PM_DB=/tmp/x")
        self.assertNotIn(mark, "\n".join(conn.iterdump()))
        kinds = [e["kind"] for e in db.list_events(conn, "demo", limit=3)]
        self.assertIn("secrets_masked", kinds)
        conn.close()
        rc, out, _ = self.run_pm("doctor", "secrets")
        self.assertEqual((rc, out.strip()[:16]), (0, "no secrets found"))


class TestBoard(unittest.TestCase):
    def test_warning_module(self):
        js = board_files.served("secret-warning.js")
        self.assertIn('feature({ name: "secret-warning"', js)
        self.assertIn("/api/secret-check", js)
        self.assertIn("secrets_masked", js)
        self.assertIn("secret-warning", board_files.css())


if __name__ == "__main__":
    unittest.main()
