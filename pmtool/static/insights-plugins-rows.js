// PM local board: the rows of the Insights page's "Suggested plugins"
// section (insights-plugins.js draws them): an open suggestion with its
// count, sprints, evidence and the three answers; a created one with its
// task's state or its arrival; the line Not now or Never leaves, with
// Undo; an answered one in "Show answered". The project's words (the
// sentence, slugs, sprint names) are only ever set with textContent: a
// `code` span for each backticked part of a sentence, never markup.
// Every control carries data-k, so a rebuilt row gets the focus back.
import { el, enc, feature, state, ui } from "/core.js";
import { day, openTask } from "/insights-receipts.js";
import { entryUrl, openUrl } from "/kb-events.js";

var SHOW = 3;
var KIND = { command: "a command", check: "a check that can stop a merge until its evidence is there",
             panel: "a board panel", page: "not a plugin: a convention page, which is in every brief" };
var STATUS = { backlog: ["Backlog", "neutral"], in_progress: ["In progress", "progress"], review: ["In review", "you"],
               blocked: ["Blocked", "danger"], done: ["Done", "accent"] };
export var HINTS = {
  create: "Files a task for the PM to build it; it arrives disabled",
  page: "Adds this step to every brief as a convention page, once you confirm it",
  later: "Hides it for 5 sprints or until it comes up more",
  never: "Hides it for good, however often it comes up",
  undo: "Takes your answer back; the suggestion can show again"
};
var uid = 0;

// What a suggestion is about, in a sentence (as the Activity feed says it).
export function about(s) {
  if (s.detector === "brief_step") return "a step written into many briefs";
  var id = String(s.id || ""), i = id.indexOf(":");
  return s.plugin || (i < 0 ? id : id.slice(i + 1));
}

// `text` with each `backticked` part in a code span; text nodes only.
function prose(p, text) {
  String(text || "").split("`").forEach(function (part, i) {
    if (!part) return;
    p.append(i % 2 ? el("code", null, part) : document.createTextNode(part));
  });
  return p;
}

function link(text, href, onClick, k, cls) {
  var a = el("a", cls || null, text);
  a.href = href;
  a.dataset.k = k;
  if (href.charAt(0) === "/") a.dataset.route = "";
  if (onClick) a.addEventListener("click", function (e) {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    onClick(a);
  });
  return a;
}
function q(path) { return path + (state.project ? "?project=" + enc(state.project) : ""); }
function taskLink(slug) { return link(slug, "#", function (a) { openTask(slug, a); }, "task:" + slug, "mono"); }

// "Word: a, b, c and 4 more"; the rest opens in place and stays open
// across polls (`opened`).
function group(s, gid, word, items, make, opened) {
  var span = el("span", "psg-group");
  span.append(el("span", "psg-k", word + ": "));
  items.slice(0, SHOW).forEach(function (x, i) { if (i) span.append(", "); span.append(make(x)); });
  var rest = items.slice(SHOW);
  if (!rest.length) return span;
  var id = s.id + "|" + gid, open = opened.has(id), box = el("span", "psg-rest");
  box.hidden = !open;
  rest.forEach(function (x) { box.append(", ", make(x)); });
  var b = el("button", "psg-more", open ? "fewer" : "and " + rest.length + " more");
  b.type = "button";
  b.dataset.k = "more:" + gid;
  b.setAttribute("aria-expanded", String(open));
  b.setAttribute("aria-label", (open ? "Show fewer " : "Show " + rest.length + " more ") + word.toLowerCase());
  b.addEventListener("click", function () {
    var now = box.hidden;
    box.hidden = !now;
    b.setAttribute("aria-expanded", String(now));
    b.textContent = now ? "fewer" : "and " + rest.length + " more";
    b.setAttribute("aria-label", (now ? "Show fewer " : "Show " + rest.length + " more ") + word.toLowerCase());
    if (now) opened.add(id); else opened.delete(id);
  });
  span.append(box, " ", b);
  return span;
}

function plain(x) { return el("span", null, x); }

// Counted: the occurrences and the sprints they fall in.
function counted(s, opened) {
  var p = el("p", "psg-count"), sv = s.saving || {}, ev = s.evidence || {};
  var c = el("span", "psg-group");
  c.append(el("span", "psg-k", "Counted: "), el("strong", null, sv.text || "nothing counted"));
  p.append(c);
  var sprints = ev.sprints || [];
  if (sprints.length) p.append(group(s, "sprints", sprints.length === 1 ? "Sprint" : "Sprints", sprints, plain, opened));
  return p;
}

function evidence(s, opened) {
  var ev = s.evidence || {}, p = el("p", "psg-ev");
  var tasks = ev.tasks || [], kb = ev.kb || [], tri = ev.triage || [], reqs = ev.requests || [];
  if (tasks.length) p.append(group(s, "tasks", tasks.length === 1 ? "Task" : "Tasks", tasks, taskLink, opened));
  if (kb.length) p.append(group(s, "kb", "Knowledge base", kb, function (x) {
    return link(x, entryUrl(null, x), function (a) { openUrl(a.getAttribute("href")); }, "kb:" + x, "mono");
  }, opened));
  if (tri.length) p.append(group(s, "triage", "Triage", tri, function (n) { return link("#" + n, q("/triage"), null, "tri:" + n); }, opened));
  if (reqs.length) p.append(group(s, "requests", reqs.length === 1 ? "Request" : "Requests", reqs, function (n) {
    return link("#" + n, "#", function (a) { if (ui.openAsk) ui.openAsk({ project: state.project, id: n, from: a }); }, "req:" + n);
  }, opened));
  return p.childNodes.length ? p : null;
}

function what(s) {
  var p = el("p", "psg-what");
  if (s.kind === "page" || !s.plugin) { p.append(KIND[s.kind] ? "What it would be: " + KIND[s.kind] + "." : ""); return p; }
  p.append("What it would be: the plugin ", el("code", null, s.plugin), ", " + (KIND[s.kind] || s.kind) + ".");
  return p;
}

// A button with its words beside it, saying what it does.
function choice(label, k, hint, w, acts, run, cls) {
  var wrap = el("div", "psg-choice"), b = el("button", cls || null, label), h = el("p", "psg-hint", hint);
  h.id = "psg-h-" + (++uid);
  b.type = "button";
  b.dataset.k = k;
  b.setAttribute("aria-describedby", h.id + " " + w.sid);
  if (acts.busy.has(w.id)) b.setAttribute("aria-disabled", "true");
  b.addEventListener("click", function () { if (b.getAttribute("aria-disabled") !== "true") run(b); });
  wrap.append(b, h);
  return wrap;
}

function errorLine(w, acts) {
  var t = acts.errors.get(w.id);
  if (!t) return null;
  var p = el("p", "field-error psg-error", t);
  p.setAttribute("role", "alert");
  return p;
}

function shell(w, cls) {
  var li = el("li", "psg " + (cls || ""));
  li.tabIndex = -1;
  w.sid = "psg-s-" + (++uid);
  return li;
}

function sentence(w) {
  var s = w.s, p = prose(el("p", "psg-sentence"), s.sentence || "A plugin suggestion about " + about(s) + ".");
  p.id = w.sid;
  return p;
}

// An open suggestion.
export function item(w, acts) {
  var s = w.s, li = shell(w);
  li.append(sentence(w), what(s), counted(s, acts.opened));
  var ev = evidence(s, acts.opened);
  if (ev) li.append(ev);
  if (s.answer && s.answer.back) {
    li.append(el("p", "psg-back", "Back: you chose Not now on " + day(s.answer.at) + ", and it has come up again since."));
  }
  if (!acts.network) {
    var row = el("div", "psg-acts");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", "Your answer");
    row.append(
      choice("Create it", "create", s.kind === "page" ? HINTS.page : HINTS.create, w, acts, function (b) { acts.create(s, b); }),
      choice("Not now", "later", HINTS.later, w, acts, function () { acts.answer(s, "later"); }),
      choice("Never suggest this again", "never", HINTS.never, w, acts, function () { acts.answer(s, "never"); }));
    li.append(row);
    var e = errorLine(w, acts);
    if (e) li.append(e);
  }
  return li;
}

function undoButton(w, acts, hint) {
  return choice("Undo", "undo", hint || HINTS.undo, w, acts, function () { acts.answer(w.s, "undo"); }, "psg-undo");
}

// A created suggestion: its task and the task's state, then its arrival.
export function made(w, acts) {
  var s = w.s, a = s.answer || {}, li = shell(w, "psg-made");
  li.append(sentence(w));
  var p = el("p", "psg-state");
  if (a.entry) {
    p.append("Added as the convention ", link(a.entry, entryUrl(null, a.entry), function (x) { openUrl(x.getAttribute("href")); },
                                               "kb:" + a.entry, "mono"), " on " + day(a.at) + ".");
  } else if (a.arrived && a.arrived.enabled) {
    p.append("Enabled on " + day(a.arrived.enabled.at) + ". Built in ", a.task ? taskLink(a.task) : "its task", ".");
  } else if (a.arrived) {
    var name = s.plugin || a.plugin || "NAME";
    p.append(el("strong", null, "Arrived, not enabled: "), "read ", el("code", null, ".pm/plugins/" + name + "/"),
             " and run ", el("code", null, "pm plugin enable " + name), " in a terminal in the repository. Built in ");
    p.append(a.task ? taskLink(a.task) : "its task", ".");
  } else if (a.task) {
    p.append("Filed as ", taskLink(a.task), " ");
    var st = STATUS[w.st];
    if (st) { var b = el("span", "badge", st[0]); b.dataset.tone = st[1]; p.append(b); }
    else p.append("(not on the board)");
    p.append(" on " + day(a.at) + ". The plugin arrives disabled.");
  } else p.append("You chose Create it on " + day(a.at) + ".");
  li.append(p);
  if (!acts.network) {
    var row = el("div", "psg-acts");
    row.append(undoButton(w, acts, a.task && !a.arrived ? "Takes your answer back; the task stays" : HINTS.undo));
    li.append(row);
    var e = errorLine(w, acts);
    if (e) li.append(e);
  }
  return li;
}

var GONE = { later: "You put off the suggestion about %s: it comes back after 5 more sprints, or sooner if it comes up more.",
             never: "You turned down the suggestion about %s for good." };

// The line Not now or Never leaves where the suggestion was.
export function receipt(w, acts) {
  var li = shell(w, "psg-receipt"), p = el("p", "psg-state", GONE[w.r.answer].replace("%s", about(w.s)));
  p.id = w.sid;
  li.append(p);
  if (!acts.network) {
    var row = el("div", "psg-acts");
    row.append(undoButton(w, acts));
    li.append(row);
    var e = errorLine(w, acts);
    if (e) li.append(e);
  }
  return li;
}

var ANSWERED = { later: "Not now", never: "Never suggest this again" };

// "Show answered": one put off or turned down.
export function answeredRow(w, acts) {
  var s = w.s, a = s.answer || {}, li = shell(w, "psg-old");
  li.append(sentence(w));
  li.append(el("p", "psg-state", "You chose " + (ANSWERED[a.answer] || a.answer) + " on " + day(a.at) + "."));
  if (!acts.network) {
    var row = el("div", "psg-acts");
    row.append(undoButton(w, acts));
    li.append(row);
    var e = errorLine(w, acts);
    if (e) li.append(e);
  }
  return li;
}

feature({ name: "insights-plugins-rows", order: 544 });
