"""An in-memory stand-in for static/prefs.js, for the node tests of modules
that keep their choices with it (closed.js, activity-rail.js, cmdk.js, ...).

Write ``PREFS_STUB`` next to the module under test as ``prefs.js`` (or
``prefs.mjs``) and point its ``"/prefs.js"`` import at it. The test script
can seed values before importing the module (``globalThis.__prefs = {key:
value}``; a project's pref is ``"<project>\\n<key>"``), read what was saved
from the same object, and play a change made in another browser with
``globalThis.__firePref(key, value, project)``. tests/test_board_prefs.py
tests the real module.
"""

PREFS_STUB = r"""
const store = globalThis.__prefs || (globalThis.__prefs = {});
const local = globalThis.__local || (globalThis.__local = {});
const subs = {};
function id(k, p) { return p ? p + "\n" + k : k; }
function copy(v) { return v && typeof v === "object" ? JSON.parse(JSON.stringify(v)) : v; }
export function getPref(k, fb, p) { const v = store[id(k, p)]; return v === undefined ? fb : copy(v); }
export function setPref(k, v, p) {
  if (k.indexOf("plugins.") === 0) throw new Error(k + " is reserved");
  if (v === null || v === undefined) delete store[id(k, p)]; else store[id(k, p)] = copy(v);
}
export function onPref(k, fn) {
  (subs[k] = subs[k] || []).push(fn);
  return () => { subs[k] = subs[k].filter((f) => f !== fn); };
}
export function prefsReady() { return Promise.resolve(); }
export function loadPrefs() { return Promise.resolve(true); }
export function refreshPrefs() { return Promise.resolve(); }
export function readLocal(k) { return k in local ? copy(local[k]) : null; }
export function writeLocal(k, v) { if (v === null || v === undefined) delete local[k]; else local[k] = copy(v); }
globalThis.__firePref = (k, v, p) => {
  if (v === null || v === undefined) delete store[id(k, p)]; else store[id(k, p)] = copy(v);
  (subs[k] || []).forEach((fn) => fn(copy(v), p || ""));
};
"""
