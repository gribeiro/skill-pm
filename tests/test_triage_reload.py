"""The Triage page's loading (leftovers-s19-views-and-guards, items 2 and
3; pmtool/static/triage.js): renders while a load runs start no new one,
so slow replies still land; after a project switch the other project's
items are gone at once, before the new ones arrive. triage.js runs in node
with its imports stubbed and the API's replies held until the test lets
them go."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "pmtool", "static")
NODE = shutil.which("node")

STUBS = {
    "core.js": """
export const ALL = "__all__";
export const state = { ready: true, project: "a", view: "triage",
                       projects: [{ name: "a" }, { name: "b" }] };
export const ui = {};
export const calls = [];
export function api(method, url) {
  return new Promise(function (resolve) { calls.push({ url, resolve }); });
}
export function feature(f) { globalThis.__feature = f; }
export function eventKind() {}
export const $ = () => null, ago = () => "", el = () => ({}),
  enc = encodeURIComponent, go = () => {}, when = () => "";
""",
    "cmdk.js": "export function registerCommand() {}",
    "header-icons.js": "export function headerIcon() {}",
    "keys.js": "export function announce() {}\nexport function typing() "
               "{ return false; }",
    "go-keys.js": "export function goKey() {}",
    "meta-line.js": "export function fillMeta() {}",
    "reconcile.js": "export function syncChildren() {}",
    "triage-forms.js": "export function formOpen() { return false; }\n"
                       "export function startAction() {}\n"
                       "export function closeForm() {}",
    "triage-pane.js": "export const SOURCE = {};\nexport function "
                      "paintPane() {}\nexport function resetPane() {}\n"
                      "export function statusText() {}\nexport function "
                      "taskLink() {}",
}

RUN = r"""
globalThis.document = { documentElement: { classList: { toggle() {} } } };
const C = await import("./core.js");
const T = await import("./triage.js");
const f = globalThis.__feature;
const tick = () => new Promise((r) => setTimeout(r, 0));
const out = {};
for (let i = 0; i < 5; i++) f.render();
out.loadsWhileSlow = C.calls.length;
C.calls[0].resolve({ items: [{ id: 1, status: "new", title: "A's item" }] });
await tick();
out.landed = !!T.itemByKey("a#1");
f.render();
out.loadsAfter = C.calls.length;
C.state.project = "b";
f.render();
out.staleGone = T.itemByKey("a#1") === null;
f.render(); f.render();
out.loadsForB = C.calls.length - out.loadsAfter;
C.calls[C.calls.length - 1].resolve({ items: [{ id: 7, status: "new" }] });
await tick();
out.bLanded = !!T.itemByKey("b#7");
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TriageLoading(unittest.TestCase):
    def test_one_load_at_a_time_and_no_stale_list(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(STATIC, "triage.js"), encoding="utf-8") as f:
            src = f.read()
        for name in STUBS:
            src = src.replace('from "/%s"' % name, 'from "./%s"' % name)
        files = dict(STUBS, **{"triage.js": src, "run.mjs": RUN,
                               "package.json": '{"type": "module"}'})
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out, {"loadsWhileSlow": 1, "landed": True,
                               "loadsAfter": 1, "staleGone": True,
                               "loadsForB": 1, "bLanded": True})


if __name__ == "__main__":
    unittest.main()
