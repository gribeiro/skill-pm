// PM local board: the G-prefixed navigation keys (G then I, S, T...), one
// rule for every page that has one:
//   - G (not typing, no dialog open) starts a sequence and shows a hint
//     listing the letters: "G… I Inbox, S Settings, T Triage" (each a
//     fact with a gap between, meta-line.js metaGap);
//   - while the hint shows (GO_MS), the next key belongs to the sequence: a
//     listed letter always navigates, never a card's own key (T transcript,
//     S status); Esc cancels it; any other key ends it and works as usual;
//   - after GO_MS with no key, the hint goes away and the sequence is over.
// Pages register their letter with goKey("t", "Triage", openTriage). The
// listener is added when this module loads (window, capture phase), so it
// runs before every listener a feature adds in its bind().
import { announce, typing } from "/keys.js";
import { metaGap } from "/meta-line.js";

export var GO_MS = 1000;
var keys = [], pending = false, timer = null, hint = null;

// One letter after G: key is the lowercase letter, label the page's name.
export function goKey(key, label, run) {
  keys = keys.filter(function (k) { return k.key !== key; }).concat([{ key: key, label: label, run: run }]);
  keys.sort(function (a, b) { return a.label.localeCompare(b.label); });
}

// For plugins (plugins.js's board.goKey): whether a letter is taken, and
// removing a registration again.
export function goKeyTaken(key) { return keys.some(function (k) { return k.key === key; }); }
export function dropGoKey(key, run) {
  keys = keys.filter(function (k) { return !(k.key === key && k.run === run); });
}

export function goPending() { return pending; }

function dialogOpen() { return !!document.querySelector("dialog[open]"); }

function showHint() {
  if (!hint) {
    hint = document.createElement("div");
    hint.className = "go-hint";
    hint.setAttribute("aria-hidden", "true"); // announce() says it instead
    document.body.append(hint);
  }
  hint.replaceChildren(document.createTextNode("G…"));
  keys.forEach(function (k, i) {
    var kbd = document.createElement("kbd");
    kbd.textContent = k.key.toUpperCase();
    hint.append(i ? metaGap() : " ", kbd, " " + k.label);
  });
  hint.hidden = false;
}

export function cancelGo() {
  pending = false;
  clearTimeout(timer);
  timer = null;
  if (hint) hint.hidden = true;
}

function start() {
  pending = true;
  showHint();
  announce("Go to: " + keys.map(function (k) { return k.key.toUpperCase() + " " + k.label; }).join(", ") +
           ". Escape cancels.");
  clearTimeout(timer);
  timer = setTimeout(cancelGo, GO_MS);
}

function onKey(e) {
  if (e.defaultPrevented || e.isComposing) return;
  var k = (e.key || "").toLowerCase();
  if (k === "shift" || k === "control" || k === "alt" || k === "meta") return;
  if (typing(e.target) || typing(document.activeElement) || dialogOpen()) { if (pending) cancelGo(); return; }
  var plain = !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey;
  if (k === "g" && plain) {
    if (!e.repeat && keys.length) start(); // G again starts over
    return;
  }
  if (!pending) return;
  var hit = plain && keys.filter(function (x) { return x.key === k; })[0];
  cancelGo();
  if (k !== "escape" && !hit) return; // not part of the sequence: works as usual
  e.preventDefault();
  e.stopImmediatePropagation();
  if (hit) hit.run();
}

window.addEventListener("keydown", onKey, true);
window.addEventListener("pointerdown", function () { if (pending) cancelGo(); }, true);
