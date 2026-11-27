// PM local board: warn before saving text that looks like it holds a
// secret. Agent text is masked when it is written (pmtool/text_mask.py);
// what you type is stored as you typed it, so while you type in any
// text box (a task's title or detail, a comment, a sprint update, a
// triage item, a request to the PM) the text is checked with POST
// /api/secret-check and, if it looks like it holds a private key, an API
// key, a JWT or the like, a warning shows under the box. Nothing is
// blocked or changed. Also the Activity feed's sentence for
// "secrets_masked" (pm doctor secrets --fix).
import { api, eventKind, feature } from "/core.js";
import { announce } from "/keys.js";

var WAIT_MS = 400;
var MIN_LEN = 16;     // shorter text can't hold any of the patterns
var timers = new WeakMap();
var shown = new WeakMap();   // box -> its warning element
var asked = new WeakMap();   // box -> the text last checked

function checked(box) {
  if (!box || box.disabled || box.readOnly) return false;
  if (box.closest("[data-no-secret-check]")) return false;
  if (box.tagName === "TEXTAREA") return true;
  return box.tagName === "INPUT" && (box.type === "text" || !box.getAttribute("type"));
}

function clear(box) {
  var w = shown.get(box);
  if (!w) return;
  w.remove();
  shown.delete(box);
  var id = "secret-warning-" + idOf(box);
  var rest = describedBy(box).filter(function (x) { return x !== id; });
  if (rest.length) box.setAttribute("aria-describedby", rest.join(" "));
  else box.removeAttribute("aria-describedby");
}

function describedBy(box) {
  return (box.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean);
}

var nextId = 1;
var ids = new WeakMap();
function idOf(box) {
  if (!ids.has(box)) ids.set(box, nextId++);
  return ids.get(box);
}

function show(box, text) {
  var w = shown.get(box);
  var fresh = !w || !w.isConnected;
  if (fresh) {
    w = document.createElement("p");
    w.className = "secret-warning";
    w.id = "secret-warning-" + idOf(box);
    box.insertAdjacentElement("afterend", w);
    shown.set(box, w);
  }
  if (w.textContent !== text) {
    w.textContent = text;
    announce(text);
  }
  var list = describedBy(box);
  if (list.indexOf(w.id) === -1) box.setAttribute("aria-describedby", list.concat(w.id).join(" "));
}

function check(box) {
  var text = box.value || "";
  if (text.length < MIN_LEN) {
    asked.delete(box);
    clear(box);
    return;
  }
  if (asked.get(box) === text) return;
  asked.set(box, text);
  api("POST", "/api/secret-check", { text: text }).then(function (r) {
    if (box.value !== text) return;     // typed on since: a later check
    if (r && r.warning) show(box, r.warning);
    else clear(box);
  }).catch(function () { /* the check is a courtesy: never block typing */ });
}

function onInput(ev) {
  var box = ev.target;
  if (!checked(box)) return;
  clearTimeout(timers.get(box));
  timers.set(box, setTimeout(function () { check(box); }, WAIT_MS));
}

eventKind("secrets_masked", { board: false, sentence: function (d) {
  var n = d.rows || 0;
  return ["Secrets were masked in " + n + " place" + (n === 1 ? "" : "s") +
          " (pm doctor secrets)"];
} });

function bindSecretWarning() {
  document.addEventListener("input", onInput, true);
}

feature({ name: "secret-warning", order: 330, bind: bindSecretWarning });
