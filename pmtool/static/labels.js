// PM local board: task labels. The chips in a card's meta row (board.js)
// and the detail sheet's label editor (detail.js). The label filter is in
// filter.js. Names follow db.clean_label(): trimmed, lowercased, 1-32
// characters of [a-z0-9][a-z0-9 _-]*, at most 8 per task, sorted.
import { $, el, findTask, state } from "/core.js";

export var MAX_LABELS = 8, MAX_LEN = 32, CARD_SHOWN = 3;
var NAME = /^[a-z0-9][a-z0-9 _-]*$/;
// Chip tones: pairs of existing tokens that pass contrast in both themes
// (scripts/contrast_check.py lists them). The name is the text, so the tone
// never carries meaning on its own.
export var TONES = 4;

export function labelsOf(t) {
  return t && Array.isArray(t.labels) ? t.labels : [];
}

// {name} or {error} for raw input, by the server's rules.
export function cleanLabel(raw) {
  var s = String(raw || "").split(/\s+/).filter(Boolean).join(" ").toLowerCase();
  if (!s) return { error: "Type a label name" };
  if (s.length > MAX_LEN) return { error: "Labels are at most " + MAX_LEN + " characters" };
  if (!NAME.test(s)) return { error: "Use a-z, 0-9, spaces, - and _, starting with a letter or digit" };
  return { name: s };
}

// The same tone for the same name everywhere (a small string hash).
export function tone(name) {
  var h = 0;
  for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return h % TONES;
}

function chip(name, tag) {
  var c = el(tag || "span", "label-chip", name);
  c.dataset.tone = String(tone(name));
  c.title = name;
  return c;
}

// The card's chips: the first CARD_SHOWN labels, then "+N" for the rest.
export function labelChips(t) {
  var names = labelsOf(t);
  if (!names.length) return null;
  var wrap = el("span", "labels");
  wrap.append(el("span", "sr-only", "Labels: "));
  names.slice(0, CARD_SHOWN).forEach(function (n) { wrap.append(chip(n)); });
  if (names.length > CARD_SHOWN) {
    var rest = names.slice(CARD_SHOWN);
    var more = el("span", "label-more", "+" + rest.length);
    more.title = rest.join(", ");
    more.append(el("span", "sr-only", " more: " + rest.join(", ")));
    wrap.append(more);
  }
  return wrap;
}

// ------------------------------------------------------------ editor

var editFn = null, shownId = null, sig = null, refocus = null;

function say(text) { $("detail-labels-state").textContent = text || ""; }

// Every label on the loaded tasks (suggestions for the add box), sorted.
export function knownLabels(tasks) {
  var seen = {};
  (tasks || []).forEach(function (t) { labelsOf(t).forEach(function (n) { seen[n] = true; }); });
  return Object.keys(seen).sort();
}

export function renderLabels(t) {
  var list = $("detail-labels"), input = $("detail-label-new");
  if (shownId !== t.id) { shownId = t.id; sig = null; input.value = ""; say(""); }
  var names = labelsOf(t);
  var key = JSON.stringify(names);
  if (sig !== key) {
    sig = key;
    list.textContent = "";
    names.forEach(function (n) {
      var li = chip(n, "li");
      var x = el("button", "label-remove", "×");
      x.type = "button";
      x.dataset.label = n;
      x.setAttribute("aria-label", "Remove label " + n);
      x.title = "Remove label";
      li.append(x);
      list.append(li);
    });
    if (!names.length) list.append(el("li", "muted small", "No labels"));
    // After a removal: the next chip's button, else the add box.
    if (refocus !== null) {
      var btns = list.querySelectorAll(".label-remove");
      (btns[Math.min(refocus, btns.length - 1)] || input).focus();
      refocus = null;
    }
  }
  var full = names.length >= MAX_LABELS;
  input.disabled = full;
  input.placeholder = full ? "At most " + MAX_LABELS + " labels" : "Add a label";
  var opts = $("label-options"), known = knownLabels(state.tasks).filter(function (n) { return names.indexOf(n) < 0; });
  var osig = known.join("\n");
  if (opts.dataset.sig !== osig) {
    opts.dataset.sig = osig;
    opts.replaceChildren.apply(opts, known.map(function (n) { return new Option(n, n); }));
  }
}

function setLabels(t, names, done) {
  var id = t.id;
  editFn(id, { labels: names.slice().sort() }).then(function () {
    if (state.openId !== id) return;
    say(state.errors[id] ? "Not saved" : done);
  });
}

// `edit` is detail.js's optimistic write.
export function bindLabels(edit) {
  editFn = edit;
  $("detail-label-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var t = state.openId && findTask(state.openId);
    if (!t) return;
    var input = $("detail-label-new"), names = labelsOf(t);
    var r = cleanLabel(input.value);
    if (r.error) { say(r.error); return; }
    if (names.indexOf(r.name) >= 0) { say("Already labelled " + r.name); input.select(); return; }
    if (names.length >= MAX_LABELS) { say("At most " + MAX_LABELS + " labels"); return; }
    input.value = "";
    setLabels(t, names.concat([r.name]), "Added " + r.name);
  });
  $("detail-labels").addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".label-remove") : null;
    var t = b && state.openId && findTask(state.openId);
    if (!t) return;
    var name = b.dataset.label;
    refocus = Array.prototype.indexOf.call($("detail-labels").querySelectorAll(".label-remove"), b);
    setLabels(t, labelsOf(t).filter(function (n) { return n !== name; }), "Removed " + name);
  });
}
