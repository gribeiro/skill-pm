"""A model's name in each host (``options.host_alias``, docs/routing.md):
checked like other identifiers (model_registry.check_host_alias), set with
``pm model add|update --host-alias HOST=NAME`` and in Settings > Models'
form ("Name in each host", every provider); the list says which hosts run
each model. The Chrome checks need PM_BROWSER_TESTS=1."""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from pmtool import cli, db, model_registry, plugin_trust, routing, text_mask
from tests import board_files
from tests.test_board_leftovers_4 import BROWSER, Browser
from tests.test_server import ServerTestCase

FAKE_KEY = "sk-" + "ant-api03-" + "Zx9" * 12


class Registry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dbfile = os.path.join(tmp.name, "pm.db")
        p = mock.patch.dict(os.environ, {"PM_DB": self.dbfile,
                                         "PM_HOME": os.path.join(tmp.name, "h")})
        p.start()
        self.addCleanup(p.stop)
        self.conn = db.connect(self.dbfile)
        self.addCleanup(self.conn.close)

    def pm(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        env = {k: v for k, v in os.environ.items()
               if k not in plugin_trust.AGENT_ENVS}
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_checked_and_cleaned(self):
        check = model_registry.check_host_alias
        self.assertEqual(check({"codex": " gpt-5-codex ", "antigravity": "",
                                "claude-code": None}),
                         {"codex": "gpt-5-codex"})
        for bad, words in (("x", "must be an object"),
                           ({"zed": "a"}, "unknown host 'zed'"),
                           ({"codex": "a b"}, "the name in Codex must be"),
                           ({"antigravity": 3}, "the name in Antigravity"),
                           ({"codex": "x" * 65}, "1 to 64")):
            with self.assertRaisesRegex(ValueError, words):
                check(bad)
        with self.assertRaises(text_mask.SecretLike) as e:
            check({"claude-code": FAKE_KEY})
        self.assertIn("name in Claude Code", str(e.exception))
        self.assertNotIn(FAKE_KEY, str(e.exception))

    def test_cli_flags_merge_and_drop(self):
        rc, out, err = self.pm("--json", "model", "add", "gpt", "--provider",
                               "openai", "--model-id", "gpt-5",
                               "--host-alias", "codex=gpt-5-codex",
                               "--host-alias", "antigravity=pro")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["options"]["host_alias"],
                         {"codex": "gpt-5-codex", "antigravity": "pro"})
        rc, out, err = self.pm("model", "update", "gpt", "--host-alias",
                               "codex=", "--option", "timeout=60")
        self.assertEqual(rc, 0, err)
        self.assertIn("sub-agent in: Antigravity as pro", out)
        m = model_registry.get(self.conn, "gpt")
        self.assertEqual(m["options"], {"host_alias": {"antigravity": "pro"},
                                        "timeout": 60})
        rc, _, err = self.pm("model", "update", "gpt", "--host-alias",
                             "antigravity=")
        self.assertEqual(model_registry.get(self.conn, "gpt")["options"],
                         {"timeout": 60})  # the last one gone: no key left
        for bad, words in (("zed=x", "HOST one of claude-code, codex"),
                           ("codex", "HOST=NAME"),
                           ("codex=a b", "the name in Codex must be"),
                           ("codex=" + FAKE_KEY, "looks like it contains a "
                                                 "secret")):
            rc, out, err = self.pm("model", "update", "gpt", "--host-alias",
                                   bad)
            self.assertEqual(rc, 2, (bad, out))
            self.assertIn(words, err)
            self.assertNotIn(FAKE_KEY, err)
        # Routing reads what was stored.
        self.pm("model", "update", "gpt", "--host-alias", "codex=gpt-5-codex")
        m = model_registry.get(self.conn, "gpt")
        self.assertEqual(routing.host_alias(m, "codex"), "gpt-5-codex")
        self.assertIsNone(routing.host_alias(m, "claude-code"))
        rc, out, _ = self.pm("model", "show", "opus")
        self.assertIn("sub-agent in: Claude Code as opus", out)
        rc, out, _ = self.pm("model", "show", "gpt")
        self.assertIn("sub-agent in: Codex as gpt-5-codex", out)


class Api(ServerTestCase):
    def test_saved_and_refused_with_the_host_named(self):
        self.post("/api/models", {"name": "gpt", "provider": "openai",
                                  "model_id": "gpt-5",
                                  "options": {"host_alias": {"codex": "c5"}}},
                  status=201)
        m = self.post("/api/models/gpt", {"options": {"host_alias": {
            "codex": "gpt-5-codex", "antigravity": ""}}})
        self.assertEqual(m["options"], {"host_alias": {"codex": "gpt-5-codex"}})
        resp, data = self.request("POST", "/api/models/gpt", {"options": {
            "host_alias": {"antigravity": FAKE_KEY}}})
        self.assertEqual(resp.status, 400)
        self.assertIn("name in Antigravity", json.loads(data)["error"])
        self.assertNotIn(FAKE_KEY.encode(), data)


class Static(unittest.TestCase):
    def test_every_provider_gets_the_group(self):
        build = board_files.read("settings-model-build.js")
        self.assertIn('"Name in each host"', build)
        self.assertIn("the name this model has in that host's own sub-agent "
                      "tool; leave empty if the host can't run it".lower(),
                      build.lower().replace('" +\n    "', ""))
        form = board_files.read("settings-model-form.js")
        # Not tied to a provider: no hidden toggling of the group in sync().
        self.assertNotIn("wrap.hosts", form)


VIEWS = ((390, 844), (1024, 768), (1440, 900))
OVERFLOW = ("(() => { const d = document.documentElement, f = document.querySelector('.mf-hosts');"
            " return {page: d.scrollWidth - window.innerWidth, box: f.scrollWidth - f.clientWidth}; })()")


def prepare(conn):
    model_registry.add(conn, "gpt", provider="openai", model_id="gpt-5",
                       options={"timeout": 60})


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class InChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=6, prepare=prepare)

    def scheme(self, s):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": s}])

    def edit(self, name):
        b = self.b
        b.open("/settings/models?project=demo")
        b.wait("!!document.querySelector('[data-k=\"edit:%s\"]')" % name, timeout=8)
        b.js("document.querySelector('[data-k=\"edit:%s\"]').click(), 1" % name)
        b.wait("!!document.querySelector('.model-form:not([hidden]) .mf-hosts')")

    def stored(self):
        conn = db.connect(self.b.db_path)
        try:
            return model_registry.get(conn, "gpt")["options"]
        finally:
            conn.close()

    def test_at_each_width_and_scheme(self):
        b = self.b
        for w, h in VIEWS:
            for s in ("light", "dark"):
                with self.subTest(width=w, scheme=s):
                    b.size(w, h, touch=w == 390)
                    self.scheme(s)
                    self.edit("gpt")
                    b.js("document.querySelector('.mf-hosts').scrollIntoView({block: 'center'}), 1")
                    time.sleep(0.2)
                    st = b.js(OVERFLOW)
                    self.assertLessEqual(st["page"], 0, st)
                    self.assertLessEqual(st["box"], 0, st)
                    self.assertEqual(b.shown_order(".mf-hosts label"),
                                     ["Claude Code", "Codex", "Antigravity"])
                    self.assertEqual(b.shown_order(".mf-actions button")[-1], "Save changes")
                    b.shot("host-alias-form-%d-%s" % (w, s))
                    # The other providers have it too.
                    for p in ("anthropic", "openai-compatible", "command"):
                        b.js("document.querySelector('input[name=mf-provider][value=\"%s\"]').click(), 1" % p)
                        self.assertTrue(b.js("!!document.querySelector('.mf-hosts').offsetParent"), p)
                    b.js("document.querySelector('input[name=mf-provider][value=\"openai\"]').click(), 1")
                    b.key("Escape")

    def test_save_shows_in_the_list_and_refuses_a_secret(self):
        b = self.b
        b.size(1440, 900)
        self.scheme("light")
        self.edit("gpt")
        b.js("document.getElementById('mf-alias-codex').focus(), 1")
        b.cdp.call("Input.insertText", text="gpt-5-codex")
        b.key("Enter")  # Enter in a box saves
        end = time.monotonic() + 8
        while self.stored().get("host_alias") is None and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(self.stored(), {"timeout": 60, "host_alias": {"codex": "gpt-5-codex"}})
        b.wait("[...document.querySelectorAll('[data-model=gpt] dd')].some(d => d.textContent === 'Codex as gpt-5-codex')",
               timeout=8)
        self.assertTrue(b.js("[...document.querySelectorAll('[data-model=opus] dd')]"
                             ".some(d => d.textContent === 'Claude Code as opus')"))
        # A secret-looking name: refused by the server, shown under its box.
        b.js("document.getElementById('mf-alias-antigravity').focus(), 1")
        b.cdp.call("Input.insertText", text=FAKE_KEY)
        b.key("Enter")
        b.wait("!document.getElementById('mf-alias-antigravity-err').hidden", timeout=8)
        err = b.js("document.getElementById('mf-alias-antigravity-err').textContent")
        self.assertIn("looks like it contains a secret", err)
        self.assertEqual(b.js("document.activeElement.id"), "mf-alias-antigravity")
        self.assertEqual(self.stored()["host_alias"], {"codex": "gpt-5-codex"})
        b.shot("host-alias-secret-1440-light")
        # A malformed one is caught before sending.
        b.js("var i = document.getElementById('mf-alias-antigravity'); i.value = 'two words', 1")
        b.key("Enter")
        b.wait("document.getElementById('mf-alias-antigravity-err').textContent.indexOf('1 to 64') === 0")
        b.key("Escape")


if __name__ == "__main__":
    unittest.main()
