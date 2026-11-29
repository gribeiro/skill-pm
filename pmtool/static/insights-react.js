// PM local board: what you do about an insight (the Insights page,
// docs/design/insights-2.md, sections 5.4 and 7; the routes:
// docs/insights-store.md, section 12.5):
//   - an action ("File a task", "Add as a convention", "Add a roadmap goal",
//     "Change the setting") opens a dialog filled in from
//     GET /api/insights/<project>/<insight>/actions/<n>; nothing is saved
//     until you confirm there (POST to the same path);
//   - Dismiss and This is wrong open a short form under the insight's foot
//     for your reason (POST .../react {kind, text}); Undo brings it back;
//   - what pm can do from this board is probed once per project: the
//     reaction routes (insights-reactions) and the analyst's start route
//     (insights-analyst-run) answer 405 to a GET when they exist and 404
//     when this version of pm has none, so a board on an older pm shows
//     the controls off, with the reason, instead of failing on a click.
// A typed reason is kept per insight while the form is open, so a poll that
// rebuilds the insight puts the form back with the text and the focus.
import { api, el, enc, errorText, feature, go, state } from "/core.js";
import { say } from "/undo.js";

// Per project: {react: bool, run: bool}, or null while unknown.
var caps = {}, probing = {};

function exists(path) {
  return api("GET", path).then(function () { return true; }, function (err) {
    if (err.status === 404) return !/^not found:/.test(err.message || "");
    return err.status === 405 || !err.network;
  });
}

// What this board's pm can do for `project`; calls back once known.
export function probe(project, done) {
  if (caps[project]) { done(caps[project]); return; }
  (probing[project] = probing[project] || []).push(done);
  if (probing[project].length > 1) return;
  var base = "/api/insights/" + enc(project);
  Promise.all([exists(base + "/0/react"), exists(base + "/run")]).then(function (r) {
    caps[project] = { react: r[0], run: r[1] };
    var waiting = probing[project];
    delete probing[project];
    waiting.forEach(function (f) { f(caps[project]); });
  });
}
export function can(what) { var c = caps[state.project]; return c ? !!c[what] : false; }
export function known() { return !!caps[state.project]; }

export var OFF_REACT = "This board shows the insights but can't change them yet: acting on an insight, " +
  "dismissing it and marking it wrong come with a newer version of pm.";

function path(ins, rest) { return "/api/insights/" + enc(state.project) + "/" + ins.id + rest; }

// ------------------------------------------------------------ push back

// insight id -> {kind, text, focus}: the open form, kept across polls.
export var drafts = new Map();

var WORDS = {
  wrong: { label: "What is wrong with it?", button: "Mark as wrong", done: "Marked as wrong; saved as a correction",
           hint: "Saved to the knowledge base as a correction (analyst-corrections). The analyst reads it on every run and must not repeat the claim." },
  dismissed: { label: "Why dismiss it? (optional)", button: "Dismiss", done: "Dismissed",
               hint: "The analyst will not raise this again unless its evidence changes, and then it says what changed." }
};

// The form under `art`'s foot; `reload` refetches the page after a write.
export function pushBack(art, ins, kind, reload, keepFocus) {
  var old = art.querySelector(".ins-why-form");
  if (old) old.remove();
  var w = WORDS[kind], id = "why-" + ins.id;
  var d = drafts.get(ins.id);
  if (!d || d.kind !== kind) { d = { kind: kind, text: "" }; drafts.set(ins.id, d); }
  var f = el("form", "ins-why-form");
  f.noValidate = true;
  f.dataset.kind = kind;
  var lab = el("label", null, w.label);
  lab.htmlFor = id;
  var ta = el("textarea");
  ta.id = id;
  ta.rows = 3;
  ta.maxLength = 2000;
  ta.required = kind === "wrong";  // a dismissal's reason is optional
  ta.value = d.text;
  var hint = el("p", "hint", w.hint), err = el("p", "field-error");
  hint.id = id + "-hint";
  err.id = id + "-err";
  err.hidden = true;
  ta.setAttribute("aria-describedby", hint.id + " " + err.id);
  ta.addEventListener("input", function () { d.text = ta.value; err.hidden = true; ta.removeAttribute("aria-invalid"); });
  var row = el("div", "row"), cancel = el("button", null, "Cancel"), send = el("button", "primary", w.button);
  cancel.type = "button";
  send.type = "submit";
  cancel.addEventListener("click", function () { close(art, ins, kind); });
  row.append(cancel, send);
  f.append(lab, ta, hint, err, row);
  f.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(art, ins, kind); }
  });
  f.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = ta.value.trim();
    if (!text && kind === "wrong") {
      err.textContent = "Say what is wrong with it: the analyst learns from your words.";
      err.hidden = false;
      ta.setAttribute("aria-invalid", "true");
      ta.focus();
      return;
    }
    send.disabled = true;
    api("POST", path(ins, "/react"), { kind: kind, text: text }).then(function () {
      drafts.delete(ins.id);
      say(w.done);
      reload(ins.id);
    }, function (e2) {
      send.disabled = false;
      err.textContent = errorText(kind === "wrong" ? "Couldn't mark it as wrong: " : "Couldn't dismiss it: ", e2);
      err.hidden = false;
      ta.focus();
    });
  });
  art.querySelector(".ins-foot").after(f);
  if (!keepFocus) ta.focus();
  return f;
}

function close(art, ins, kind) {
  drafts.delete(ins.id);
  var f = art.querySelector(".ins-why-form");
  if (f) f.remove();
  var b = art.querySelector(kind === "wrong" ? ".ins-wrong" : ".ins-dismiss");
  if (b) b.focus();
}

export function undo(ins, reload) {
  return api("POST", path(ins, "/react"), { kind: "undo", text: "" }).then(function () {
    say("The insight shows again");
    reload(ins.id);
  }, function (err) { say(errorText("Couldn't undo it: ", err)); });
}

// ------------------------------------------------------------ act

var dialog = null, body = null, heading = null, returnTo = null;

function buildDialog() {
  dialog = el("dialog", "ins-act-dialog");
  dialog.id = "ins-act";
  dialog.setAttribute("aria-labelledby", "ins-act-h");
  var form = el("form", "sheet");
  form.noValidate = true;
  var head = el("div", "sheet-head"), x = el("button", "icon", "×");
  heading = el("h2", null, "");
  heading.id = "ins-act-h";
  x.type = "button";
  x.setAttribute("aria-label", "Close");
  x.addEventListener("click", function () { dialog.close(); });
  head.append(heading, x);
  body = el("div", "ins-act-body");
  form.append(head, body);
  dialog.append(form);
  dialog.addEventListener("close", function () {
    var to = returnTo;
    returnTo = null;
    if (to && to.isConnected) to.focus({ preventScroll: true });
  });
  document.body.append(dialog);
}

var LABELS = { slug: "Slug", title: "Title", detail: "Detail", priority: "Priority", summary: "Summary",
               body: "Page", goal: "Goal", rationale: "Why" };
var LONG = { detail: 8, body: 8, summary: 3, goal: 3, rationale: 4 };
var SHOWN = { file_task: ["title", "slug", "detail", "priority"], convention: ["title", "slug", "summary", "body"],
              goal: ["title", "goal", "rationale"], setting: [] };
var INTRO = {
  file_task: "It goes to Backlog, filed from this insight. Nothing is saved until you press File the task.",
  convention: "A knowledge base page every worker's brief includes from now on. Nothing is saved until you press Add the convention.",
  goal: "A proposed goal on the Roadmap, for you to approve there. Nothing is saved until you press Add the goal.",
  setting: "pm doesn't change settings from here: this records that you acted on the insight and opens Settings."
};
var CONFIRM = { file_task: "File the task", convention: "Add the convention", goal: "Add the goal", setting: "Open Settings" };
var DONE = { task: function (m) { return "Task filed: " + m.slug; }, kb: function (m) { return "Convention added: " + m.slug; },
             goal: function (m) { return "Goal proposed: #" + m.id; }, setting: function () { return "Opening Settings"; } };

function field(name, value, kind) {
  var wrap = el("div", "field"), id = "ins-act-" + name, input;
  var lab = el("label", null, LABELS[name] || name);
  lab.htmlFor = id;
  if (name === "priority") {
    input = el("select");
    ["P0", "P1", "P2"].forEach(function (p) { input.append(new Option(p, p)); });
    input.value = value || "P1";
  } else if (LONG[name]) {
    input = el("textarea");
    input.rows = LONG[name];
    input.value = value || "";
  } else {
    input = el("input");
    input.type = "text";
    input.value = value || "";
    if (name === "slug") input.className = "mono";
  }
  input.id = id;
  input.name = name;
  var err = el("p", "field-error");
  err.id = id + "-err";
  err.hidden = true;
  input.setAttribute("aria-describedby", err.id);
  wrap.append(lab, input, err);
  return wrap;
}

// Opens the dialog for action `a` of insight `ins` (`from` gets focus back).
export function act(ins, a, from, reload) {
  if (!dialog) buildDialog();
  returnTo = from;
  api("GET", path(ins, "/actions/" + a.index)).then(function (draft) {
    var kind = draft.kind || a.kind, f = draft.fields || {};
    heading.textContent = draft.label || a.label;
    var intro = el("p", "muted small", INTRO[kind] || "");
    var boxes = (SHOWN[kind] || []).map(function (n) { return field(n, f[n], kind); });
    var general = el("p", "field-error"), row = el("div", "row"), cancel = el("button", null, "Cancel");
    general.hidden = true;
    var ok = el("button", "primary", CONFIRM[kind] || "Save");
    cancel.type = "button";
    ok.type = "submit";
    cancel.addEventListener("click", function () { dialog.close(); });
    row.append(cancel, ok);
    body.replaceChildren.apply(body, [intro].concat(boxes, [general, row]));
    var form = dialog.querySelector("form");
    form.onsubmit = function (e) {
      e.preventDefault();
      var out = {};
      (SHOWN[kind] || []).forEach(function (n) { out[n] = form.elements[n].value.trim(); });
      ok.disabled = true;
      api("POST", path(ins, "/actions/" + a.index), out).then(function (res) {
        var made = (res && res.made) || {};
        dialog.close();
        say((DONE[made.kind] || DONE.setting)(made));
        reload(ins.id);
        if (kind === "setting") go((made.href || f.href || "/settings") + (state.project ? "?project=" + enc(state.project) : ""));
      }, function (err) {
        ok.disabled = false;
        var box = err.field && form.elements[err.field];
        var p = box ? document.getElementById(box.id + "-err") : general;
        p.textContent = errorText(box ? "" : "Couldn't save it: ", err);
        p.hidden = false;
        (box || ok).focus();
      });
    };
    if (!dialog.open) dialog.showModal();
    var first = form.querySelector("input, textarea, select");
    (first || ok).focus();
  }, function (err) {
    say(errorText("Couldn't open “" + a.label + "”: ", err));
  });
}

feature({ name: "insights-react", order: 541 });
