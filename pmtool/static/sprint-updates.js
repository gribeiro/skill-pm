// PM local board: sprint updates (the idea of Linear's project updates).
//   - the sprint strip shows the selected sprint's latest update as one line
//     under the goal: a health badge (text and shape, not colour alone), the
//     first line of the text, the author and its age; the phone's folded strip
//     shows only the badge;
//   - the line opens a popover with the full history (newest first, plain
//     text with its line breaks) and a small form that posts one as you;
//     your own updates have Delete (it asks inline);
//   - Activity sentences for the sprint_update kinds, a command-menu entry.
// Data: GET /api/sprint-updates/<project> once per project, again when a
// sprint event arrives. The popover lives outside the strip, so polls never
// touch the form; the strip's line is rebuilt only when its text changes.
import { $, SPRINT_PREFIX, ago, api, el, enc, errorText, eventKind, feature, state, ui, when } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce } from "/keys.js";

// A sprint's name or goal as shown: sprint-label.js's sprintText(), inline (node tests load this alone).
function sprintText(s) { return String(s == null ? "" : s).replace(/[\u0000-\u0008\u000e-\u001b\u007f-\u0084\u0086-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "").replace(/[\s\u001c-\u001f\u0085]+/g, " ").trim(); }

export var HEALTH = [["on-track", "On track"], ["at-risk", "At risk"], ["off-track", "Off track"]];
var LABEL = {};
HEALTH.forEach(function (h) { LABEL[h[0]] = h[1]; });
var WHO = { pm: "PM", you: "You", worker: "Worker" };
var SVG = "http://www.w3.org/2000/svg";
var MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
// The shape of each health, so it never rests on colour alone.
var SHAPE = { "on-track": ["circle", { cx: 5, cy: 5, r: 4.5 }],
              "at-risk": ["polygon", { points: "5,0.5 9.7,9.5 0.3,9.5" }],
              "off-track": ["rect", { x: 1, y: 1, width: 8, height: 8 }] };

var rows = [], loadedFor = null, loadSeq = 0;
var line = null, mini = null, lineBtn = null, lineSig = "";
var pop = null, open = false, F = {}, listSig = "", confirmId = null, posting = false;

// ------------------------------------------------------------ data

function selectedName() {
  if (!state.project || state.sprint.indexOf(SPRINT_PREFIX) !== 0) return null;
  var name = state.sprint.slice(SPRINT_PREFIX.length);
  return state.sprints.some(function (s) { return s.name === name; }) ? name : null;
}

function forSprint(name) {
  return rows.filter(function (u) { return u.sprint === name; });
}

function load() {
  var project = state.project, seq = ++loadSeq;
  if (!project) { rows = []; loadedFor = null; paint(); return; }
  loadedFor = project;
  api("GET", "/api/sprint-updates/" + enc(project)).then(function (data) {
    if (seq !== loadSeq || project !== state.project) return;
    rows = (data && data.updates) || [];
    paint();
  }).catch(function () { /* the strip keeps what it had; the next event retries */ });
}

// ------------------------------------------------------------ pieces

export function firstLine(text) {
  var s = String(text || "").split(/\r?\n/).map(function (l) { return l.trim(); })
    .filter(Boolean)[0] || "";
  if (s.length <= 140) return s;
  // Ends at a word, as the line itself does (word-fit.js).
  var cut = s.slice(0, 140), at = cut.lastIndexOf(" ");
  return (at > 60 ? cut.slice(0, at) : cut.slice(0, 139)).replace(/[\s,;:.]+$/, "") + "…";
}

function badge(health) {
  var b = el("span", "su-badge");
  b.dataset.health = health;
  var svg = document.createElementNS(SVG, "svg"), spec = SHAPE[health] || SHAPE["on-track"];
  svg.setAttribute("viewBox", "0 0 10 10");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "su-shape");
  var shape = document.createElementNS(SVG, spec[0]);
  Object.keys(spec[1]).forEach(function (k) { shape.setAttribute(k, spec[1][k]); });
  svg.append(shape);
  b.append(svg, el("span", null, LABEL[health] || health));
  return b;
}

function who(u) { return WHO[u.author] || u.author; }

// ------------------------------------------------------------ the strip line

function build() {
  line = el("div", "sprint-update");
  line.id = "sprint-update";
  line.hidden = true;
  lineBtn = el("button", "su-line");
  lineBtn.type = "button";
  lineBtn.id = "sprint-update-open";
  lineBtn.setAttribute("aria-haspopup", "dialog");
  lineBtn.setAttribute("aria-expanded", "false");
  lineBtn.setAttribute("aria-controls", "su-pop");
  lineBtn.addEventListener("click", function () { if (open) close(true); else openPop(); });
  line.append(lineBtn);
  mini = el("span", "su-mini");
  mini.hidden = true;
  buildPop();
}

function place() {
  var goal = $("sprint-goal"), head = document.querySelector("#sprint-strip .sprint-head");
  if (goal && line.previousElementSibling !== goal) goal.after(line);
  var h2 = $("sprint-name");
  if (head && h2 && mini.previousElementSibling !== h2) h2.after(mini);
}

function paintLine(name) {
  var list = name ? forSprint(name) : [], u = list[0];
  line.hidden = !name;
  mini.hidden = !u;
  if (!name) { lineSig = ""; return; }
  var text = u ? firstLine(u.body) : "", age = u ? ago(u.created) : "";
  var sig = u ? [u.id, u.health, text, u.author, age].join("\n") : "none\n" + name;
  if (sig === lineSig) return;
  lineSig = sig;
  if (!u) {
    lineBtn.replaceChildren(el("span", "su-empty", "No updates yet."), el("span", "su-post", "Post an update"));
    lineBtn.setAttribute("aria-label", "No sprint updates yet. Post an update");
    mini.replaceChildren();
    return;
  }
  // The one line ends at a word (word-fit.js); the button's name has it all.
  var said = el("span", "su-text");
  lineBtn.replaceChildren(badge(u.health), said, facts("su-meta", [who(u), age]));
  if (ui.keepFitting) ui.keepFitting(said, text); else said.textContent = text;
  if (list.length > 1) lineBtn.append(el("span", "su-meta su-count", list.length + " updates"));
  lineBtn.title = when(u.created);
  lineBtn.setAttribute("aria-label", "Sprint update: " + LABEL[u.health] + ". " + text + " " +
    "By " + (u.author === "pm" ? "the PM" : who(u).toLowerCase()) + ", " + age + ". Show all updates");
  mini.replaceChildren(badge(u.health));
  mini.setAttribute("aria-label", "Sprint health: " + LABEL[u.health]);
  mini.setAttribute("role", "img");
}

function paint() {
  if (!line) return;
  place();
  var name = selectedName();
  paintLine(name);
  if (open && name !== F.sprint) close(false);
  if (open) paintList();
}

// ------------------------------------------------------------ the popover

function buildPop() {
  pop = el("div", "move-menu su-pop");
  pop.id = "su-pop";
  pop.hidden = true;
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-labelledby", "su-pop-title");
  var head = el("div", "su-pop-head");
  F.title = el("h2", "su-pop-title");
  F.title.id = "su-pop-title";
  var x = el("button", "su-close", "×");
  x.type = "button";
  x.setAttribute("aria-label", "Close sprint updates");
  x.addEventListener("click", function () { close(true); });
  head.append(F.title, x);

  var form = el("form", "su-form");
  form.noValidate = true;
  var fs = el("fieldset", "su-health");
  fs.append(el("legend", null, "Health"));
  HEALTH.forEach(function (h) {
    var lab = el("label", "su-pick"), input = el("input");
    input.type = "radio";
    input.name = "su-health";
    input.value = h[0];
    lab.append(input, badge(h[0]));
    fs.append(lab);
  });
  var tl = el("label", "su-label", "Your update");
  tl.htmlFor = "su-text";
  F.text = el("textarea", "su-textarea");
  F.text.id = "su-text";
  F.text.rows = 3;
  F.text.maxLength = 16384;
  F.text.placeholder = "Done, running, what needs you";
  F.text.setAttribute("aria-describedby", "su-err");
  F.err = el("p", "field-error su-err");
  F.err.id = "su-err";
  F.err.hidden = true;
  F.post = el("button", "primary su-submit", "Post update");
  F.post.type = "submit";
  var actions = el("div", "su-actions");
  actions.append(F.post, el("span", "muted su-hint", MAC ? "⌘+Enter" : "Ctrl+Enter"));
  form.append(fs, tl, F.text, F.err, actions);
  form.addEventListener("submit", function (e) { e.preventDefault(); submit(); });
  F.text.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); }
  });
  F.form = form;

  F.hist = el("h3", "su-hist", "History");
  F.hist.id = "su-hist";
  F.hist.tabIndex = -1;
  F.list = el("ol", "su-list");
  F.list.setAttribute("aria-labelledby", "su-hist");
  F.list.addEventListener("click", onListClick);
  pop.append(head, form, F.hist, F.list);
  document.body.append(pop);

  pop.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
  });
  pop.addEventListener("focusout", function (e) {
    var to = e.relatedTarget;
    if (open && to && !pop.contains(to) && to !== lineBtn) close(false);
  });
  // Tab from the popover (the end of <body>) goes to the browser's own UI
  // first (a focusout with no target, ignored so leaving the window keeps
  // it open), then to the page's top: close when focus lands outside it.
  document.addEventListener("focusin", function (e) {
    if (open && !pop.contains(e.target) && e.target !== lineBtn) close(false);
  });
  document.addEventListener("pointerdown", function (e) {
    if (open && !pop.contains(e.target) && !lineBtn.contains(e.target)) close(false);
  }, true);
  window.addEventListener("resize", position);
}

function position() {
  if (!open) return;
  var r = lineBtn.getBoundingClientRect(), pad = 8, w = pop.offsetWidth, h = pop.offsetHeight;
  if (!r.width && !r.height) r = $("sprint-strip").getBoundingClientRect(); // folded on a phone
  var left = Math.min(r.left, window.innerWidth - w - pad), top = r.bottom + 4;
  if (top + h > window.innerHeight - pad) top = Math.max(pad, window.innerHeight - h - pad);
  pop.style.left = Math.max(pad, left) + "px";
  pop.style.top = top + "px";
}

// Facts side by side in one span, a gap between them read as ", " (the
// .meta-gap of meta-line.js, not imported: node tests load this file alone).
function facts(cls, bits) {
  var s = el("span", cls);
  bits.forEach(function (b, i) { if (i) s.append(el("span", "meta-gap", ", ")); s.append(b); });
  return s;
}

function item(u) {
  var li = el("li", "su-item");
  li.dataset.id = u.id;
  var head = el("div", "su-item-head");
  var meta = facts("su-meta", [who(u), when(u.created), ago(u.created)]);
  head.append(badge(u.health), meta);
  if (u.author === "you") {
    if (confirmId === u.id) {
      var ask = el("span", "su-confirm");
      var yes = el("button", "link su-del-yes", "Delete");
      yes.type = "button";
      yes.dataset.act = "yes";
      var no = el("button", "link su-del-no", "Cancel");
      no.type = "button";
      no.dataset.act = "no";
      ask.append(el("span", null, "Delete this update?"), no, yes);
      head.append(ask);
    } else {
      var del = el("button", "link su-del", "Delete");
      del.type = "button";
      del.dataset.act = "ask";
      del.setAttribute("aria-label", "Delete your update from " + when(u.created));
      head.append(del);
    }
  }
  li.append(head, el("p", "su-body", u.body || ""));  // plain text; CSS keeps the line breaks
  return li;
}

function paintList() {
  var list = forSprint(F.sprint);
  var sig = JSON.stringify([confirmId, list.map(function (u) { return [u.id, u.health, u.body, ago(u.created)]; })]);
  if (sig === listSig) return;
  listSig = sig;
  var had = F.list.contains(document.activeElement) ? document.activeElement : null;
  var focusKey = had ? [had.closest(".su-item").dataset.id, had.dataset.act] : null;
  F.list.replaceChildren.apply(F.list, list.length ? list.map(item) : [el("li", "su-none muted", "No updates yet.")]);
  if (focusKey) {
    var again = F.list.querySelector('.su-item[data-id="' + focusKey[0] + '"] [data-act]');
    (again || F.hist).focus({ preventScroll: true });
  }
}

function onListClick(e) {
  var b = e.target.closest("button[data-act]");
  if (!b) return;
  var id = Number(b.closest(".su-item").dataset.id), act = b.dataset.act;
  if (act === "ask") { confirmId = id; paintList(); }
  else if (act === "no") { confirmId = null; paintList(); }
  else if (act === "yes") remove(id);
}

function remove(id) {
  api("DELETE", "/api/sprint-updates/" + enc(state.project) + "/" + enc(F.sprint) + "/" + id).then(function () {
    confirmId = null;
    rows = rows.filter(function (u) { return u.id !== id; });
    paint();
    F.hist.focus({ preventScroll: true });
    announce("Update deleted");
  }).catch(function (err) { confirmId = null; paintList(); announce(errorText("Could not delete the update: ", err)); });
}

function showErr(msg) {
  F.err.hidden = !msg;
  F.err.textContent = msg || "";
  F.text.setAttribute("aria-invalid", msg ? "true" : "false");
}

function submit() {
  if (posting) return;
  var picked = pop.querySelector('input[name="su-health"]:checked');
  var body = F.text.value;
  if (!body.trim()) { showErr("Write the update first."); F.text.focus(); return; }
  showErr("");
  posting = true;
  F.post.disabled = true;
  var project = state.project, sprint = F.sprint;
  api("POST", "/api/sprint-updates/" + enc(project) + "/" + enc(sprint),
      { health: picked ? picked.value : "on-track", body: body }).then(function (u) {
    if (project === state.project) rows = [u].concat(rows.filter(function (r) { return r.id !== u.id; }));
    F.text.value = "";
    paint();
    announce("Update posted: " + LABEL[u.health]);
  }).catch(function (err) {
    showErr(err.message);
  }).then(function () { posting = false; F.post.disabled = false; });
}

function openPop() {
  var name = selectedName();
  if (!name || open) return;
  if (F.sprint !== name) {
    // Another sprint: start from its latest health. A draft stays while the sprint does.
    F.sprint = name;
    F.text.value = "";
    showErr("");
    var latest = forSprint(name)[0], h = latest ? latest.health : "on-track";
    pop.querySelectorAll('input[name="su-health"]').forEach(function (r) { r.checked = r.value === h; });
  }
  F.title.textContent = "Updates on " + sprintText(name);
  open = true;
  listSig = "";
  confirmId = null;
  paintList();
  pop.hidden = false;
  lineBtn.setAttribute("aria-expanded", "true");
  position();
  F.text.focus({ preventScroll: true });
}

function close(refocus) {
  if (!open) return;
  open = false;
  pop.hidden = true;
  confirmId = null;
  lineBtn.setAttribute("aria-expanded", "false");
  if (refocus) (lineBtn.getClientRects().length ? lineBtn : $("sprint-toggle") || lineBtn).focus({ preventScroll: true });
}

// ------------------------------------------------------------ hooks

function author(d) { return d.author === "you" ? "You" : d.author === "worker" ? "A worker" : "The PM"; }
eventKind("sprint_update", { board: false, sentence: function (d) {
  return [author(d) + " posted an update on " + (d.sprint || "a sprint") + ": " + (LABEL[d.health] || d.health) +
          (d.preview ? " (" + firstLine(d.preview) + ")" : "")];
} });
eventKind("sprint_update_delete", { board: false, sentence: function (d) {
  return ["An update on " + (d.sprint || "a sprint") + " was deleted"];
} });

function onEvents(events) {
  if (events.some(function (e) { return /^sprint_/.test(e.kind); })) load();
}

function render() {
  if (!line) return;
  if (state.ready && loadedFor !== (state.project || null)) load();
  else paint();
}

registerCommand(function () {
  var name = selectedName();
  if (!name || state.view !== "board") return [];
  return [{ id: "sprint-updates:open", title: "Post a sprint update…", group: "Sprint",
            keywords: "sprint update health status on track at risk off track history",
            run: function () { if ($("sprint-toggle") && !lineBtn.getClientRects().length) $("sprint-toggle").click(); openPop(); } }];
});

function bind() {
  build();
  setInterval(function () { if (!document.hidden) paint(); }, 60000);
}

feature({ name: "sprint-updates", order: 330, bind: bind, onEvents: onEvents, render: render });
