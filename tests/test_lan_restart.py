"""`pm serve --ensure --lan` end to end (docs/lan.md, decisions 11-12): the
detached board keeps its network listener, its page token and the
sessions across its own restart on new code; `pm serve --status` says when
it is reachable from the network; an agent's plain `--ensure` reuses it;
`pm lan off` closes it and leaves the board on this computer.

Servers run from a copy of the package (tests/test_serve_self_restart.py's
CopyCase) on free ports of 127.0.0.1, the network listener included
(PM_LAN_LOOPBACK_TEST=1: no real network address is bound)."""
import http.client
import json
import os
import re
import time
import urllib.parse
from unittest import mock

from pmtool import lan_passcode, plugin_trust
from tests.test_serve_ensure import free_port
from tests.test_serve_self_restart import CopyCase, wait_for

PASSCODE = "correct-horse-battery"


class TestLanAcrossRestarts(CopyCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, dict(
            {k: "" for k in plugin_trust.AGENT_ENVS},
            PM_LAN_LOOPBACK_TEST="1"))
        env.start()
        self.addCleanup(env.stop)
        lan_passcode.store(PASSCODE, "now", self.tmp)

    def lan_request(self, method, path, body=None, cookie=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.lport, timeout=30)
        try:
            h = {"Host": "127.0.0.1:%d" % self.lport}
            if cookie:
                h["Cookie"] = "pm_lan_%d=%s" % (self.lport, cookie)
            h.update(headers or {})
            conn.request(method, path, body, h)
            resp = conn.getresponse()
            return resp, resp.read()
        finally:
            conn.close()

    def login(self):
        resp, _ = self.lan_request(
            "POST", "/login", urllib.parse.urlencode({"passcode": PASSCODE}),
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(resp.status, 303)
        return re.match(r"pm_lan_\d+=([^;]+);",
                        resp.getheader("Set-Cookie")).group(1)

    def lan_token(self, cookie):
        _, html = self.lan_request("GET", "/", cookie=cookie)
        return re.search(rb'name="pm-write-token" content="([^"]+)"',
                         html).group(1).decode()

    def test_restart_keeps_network_access_and_sessions(self):
        self.lport = free_port()
        p = self.pm("--json", "serve", "--ensure", "--port", str(free_port()),
                    "--lan", "127.0.0.1", "--lan-port", str(self.lport))
        out = json.loads(p.stdout)
        self.port = out["port"]
        self.pids.add(out["pid"])
        self.assertEqual(out["lan"]["port"], self.lport)
        self.assertEqual(self.lan_request("GET", "/api/projects")[0].status,
                         401)
        cookie = self.login()
        token = self.lan_token(cookie)
        self.assertNotEqual(token, self.token())  # the loopback page's

        st = json.loads(self.pm("--json", "serve", "--status").stdout)
        self.assertEqual(st["lan"]["url"], "http://127.0.0.1:%d/" % self.lport)
        text = self.pm("serve", "--status").stdout
        self.assertIn("reachable from your network at http://127.0.0.1:%d/"
                      % self.lport, text)
        self.assertIn("plain HTTP", text)

        # The board's own restart on new code.
        new_build = self.change()
        new = wait_for(self.moved_to(new_build), "the new build")
        self.assertNotEqual(new["pid"], out["pid"])
        wait_for(lambda: self.lan_request("GET", "/api/build", cookie=cookie)
                 [0].status == 200, "the network listener after the restart")
        # Once the new build serves, the old process takes no more network
        # connections: it used to keep accepting on the shared socket until
        # its loopback loop ended, answering with the old build.
        old = []
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            i = json.loads(self.lan_request("GET", "/api/info",
                                            cookie=cookie)[1])
            if i["pid"] != new["pid"]:
                old.append((i["pid"], i["build"]))
        self.assertEqual(old, [])
        resp, data = self.lan_request("GET", "/api/build", cookie=cookie)
        self.assertEqual(json.loads(data)["build"], new_build)
        self.assertEqual(self.lan_token(cookie), token)
        resp, data = self.lan_request(
            "PUT", "/api/prefs", json.dumps({"scope": "global",
                                             "key": "board.x", "value": 1}),
            cookie=cookie, headers={"Content-Type": "application/json",
                                    "X-PM-Token": token})
        self.assertEqual(resp.status, 200, data)
        self.assertEqual(self.lan_request("GET", "/api/projects")[0].status,
                         401)

        # An agent's plain --ensure reuses it as it is.
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            again = json.loads(self.pm("--json", "serve", "--ensure",
                                       "--port", str(self.port)).stdout)
            self.assertTrue(again["reused"])
            refused = self.pm("serve", "--ensure", "--lan", "127.0.0.1",
                              "--port", str(self.port), check=False)
            self.assertEqual(refused.returncode, 2)
            self.assertIn("only you can open the board", refused.stderr)
        self.assertEqual(self.lan_request("GET", "/api/lan", cookie=cookie)
                         [0].status, 200)

        # Closing it keeps the board on this computer.
        off = self.pm("lan", "off").stdout
        self.assertIn("closed network access", off)
        with self.assertRaises(OSError):
            self.lan_request("GET", "/login")
        self.assertIsNotNone(self.get("/api/projects"))
        text = self.pm("serve", "--status").stdout
        self.assertIn("not reachable from your network", text)
