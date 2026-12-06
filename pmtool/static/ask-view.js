// PM local board: the views inside the Ask the PM box (ask.js), built from
// GET /api/requests/<project>/<id> (pmtool/assistant.py's view()):
//   - the request as written and a live status line (phase, what the
//     assistant is doing, time, cost, whether the PM has picked it up);
//   - the questions form: radio buttons or checkboxes per question, the
//     recommended option first, an "Other" choice with a text box on every
//     question; number keys pick an option, Enter continues;
//   - the result: what it understood, tasks filed (each opens its card),
//     instructions passed to the PM, the answer, assumptions, what happens
//     next, and what Undo did;
//   - a goal handed to the PM to plan, and the sprint it was planned into
//     (request-goal.js);
//   - a failure, said plainly, with the assistant's own text if any.
// Every value is rendered with textContent.
import { LANE_LABEL, ago, el } from "/core.js";
import { sprintLabel, sprintText } from "/sprint-label.js";
import { goalSections, planLine } from "/request-goal.js";
import { isWaiting, replyText, waitLines } from "/request-wait.js";
import { fillMeta } from "/meta-line.js";

export var OTHER = "\u0000other";

// Whether the PM has picked the request up (pmtool/request_waiting.py):
// pm_heard is "waiting", "replied" or null (the assistant or you have it).
// The status line and the rows say "The PM replied after 6 min"; while it
// waits, its wait lines (request-wait.js) say how long and when the PM
// last checked.
export var HEARD = { waiting: "Waiting for the PM", replied: "The PM replied" };
export function heardText(r) { return r && r.pm_heard === "replied" ? replyText(r) : ""; }

function section(cls, heading, id) {
  var s = el("section", "ask-sec " + cls);
  var h = el("h3", null, heading);
  if (id) { h.id = id; h.tabIndex = -1; }
  s.append(h);
  return s;
}

function list(items, cls) {
  var ul = el("ul", cls || "ask-list");
  items.forEach(function (t) { ul.append(el("li", null, t)); });
  return ul;
}

export function quote(text, created) {
  var box = el("figure", "ask-quote");
  var cap = el("figcaption", "muted small", "You asked" + (created ? " " + ago(created) : ""));
  box.append(cap, el("blockquote", null, text));
  return box;
}

function clock(since) {
  var s = Math.max(0, Math.round((Date.now() - Date.parse(since)) / 1000));
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

export function statusText(v, sending) {
  if (sending) return "Sending…";
  var bits = [v.label];
  if (v.phase === "running" && v.run && v.run.started) bits.push(clock(v.run.started));
  if (v.cost_usd) bits.push("$" + Number(v.cost_usd).toFixed(2));
  if (heardText(v)) bits.push(heardText(v));
  return bits.join(", ");
}

export function statusLine(v, sending) {
  var p = el("p", "ask-status");
  p.id = "ask-status";
  p.tabIndex = -1;
  p.dataset.tone = sending ? "running" : v.phase;
  p.append(el("span", "ask-dot"), el("span", "ask-status-text", statusText(v, sending)));
  // Waiting on the PM: the wait lines under it, in one block with it.
  var wait = sending ? null : waitLines(v);
  if (!wait) return p;
  var box = el("div", "ask-status-wrap");
  box.append(p, wait);
  return box;
}

// ------------------------------------------------------------ questions

export function questionsForm(v, draft) {
  var qs = v.questions.questions, round = v.questions.round;
  var form = el("form", "ask-q-form");
  form.noValidate = true;
  form.dataset.round = round;
  form.append(el("p", "ask-round",
    (qs.length === 1 ? "The assistant has a question" : "The assistant has " + qs.length + " questions") +
    " before it files anything (round " + round + " of 2)."));
  qs.forEach(function (q, i) {
    var fs = el("fieldset", "ask-q");
    fs.dataset.q = i;
    var lg = el("legend");
    lg.append(el("span", "ask-q-head", q.header), el("span", "ask-q-text", q.question));
    fs.append(lg);
    if (q.multi_select) fs.append(el("p", "muted small ask-q-hint", "Pick any that apply."));
    var d = draft[i] || { sel: [], other: "" };
    q.options.concat([{ label: "Other", other: true }]).forEach(function (o, j) {
      var lab = el("label", "ask-opt" + (o.other ? " ask-opt-other" : ""));
      var inp = el("input");
      inp.type = q.multi_select ? "checkbox" : "radio";
      inp.name = "ask-q" + i;
      inp.value = o.other ? OTHER : o.label;
      inp.checked = d.sel.indexOf(inp.value) >= 0;
      var txt = el("span", "ask-opt-text"), top = el("span", "ask-opt-label");
      top.append(el("kbd", null, String(j + 1)), document.createTextNode(" " + o.label));
      if (j === 0) top.append(el("span", "ask-rec", "Recommended"));
      txt.append(top);
      if (o.description) txt.append(el("span", "ask-opt-desc", o.description));
      lab.append(inp, txt);
      fs.append(lab);
      if (o.other) {
        var box = el("input", "ask-other");
        box.type = "text";
        box.maxLength = 1000;
        box.autocomplete = "off";
        box.placeholder = "Your own answer";
        box.setAttribute("aria-label", "Other answer: " + q.header);
        box.value = d.other || "";
        box.addEventListener("input", function () {
          if (box.value.trim() && !inp.checked) { inp.checked = true; inp.dispatchEvent(new Event("change", { bubbles: true })); }
        });
        fs.append(box);
      }
    });
    form.append(fs);
  });
  var err = el("p", "error");
  err.id = "ask-q-error";
  err.setAttribute("role", "alert");
  err.hidden = true;
  var go = el("button", "primary", "Continue");
  go.type = "submit";
  go.id = "ask-continue";
  var hint = el("span", "muted small ask-hint");
  hint.append(el("kbd", null, "1"), "–", el("kbd", null, String(Math.min(5, 1 + Math.max.apply(null, qs.map(function (q) { return q.options.length; }))))),
              " to pick, ", el("kbd", null, "Enter"), " to continue");
  var row = el("div", "row ask-actions");
  row.append(hint, go);
  form.append(err, row);
  return form;
}

// {answers: [{selected, other}], draft, missing: index or -1}
export function readAnswers(form) {
  var out = [], draft = {}, missing = -1;
  form.querySelectorAll("fieldset.ask-q").forEach(function (fs, i) {
    var sel = [], other = "", box = fs.querySelector(".ask-other");
    fs.querySelectorAll("input[name]").forEach(function (inp) { if (inp.checked) sel.push(inp.value); });
    if (sel.indexOf(OTHER) >= 0 || (box && box.value.trim())) other = box ? box.value.trim() : "";
    draft[i] = { sel: sel, other: box ? box.value : "" };
    var picked = sel.filter(function (s) { return s !== OTHER; });
    if (!picked.length && !other && missing < 0) missing = i;
    out.push({ selected: picked, other: other });
  });
  return { answers: out, draft: draft, missing: missing };
}

// Number keys pick the n-th choice of the question that has focus (else the
// first unanswered one); a single-choice pick moves on to the next question.
export function pickKey(form, e) {
  var n = Number(e.key);
  if (!(n >= 1 && n <= 9) || e.ctrlKey || e.metaKey || e.altKey) return false;
  if (e.target.classList && e.target.classList.contains("ask-other")) return false;
  var sets = Array.prototype.slice.call(form.querySelectorAll("fieldset.ask-q"));
  var fs = e.target.closest && e.target.closest("fieldset.ask-q");
  if (!fs) fs = sets.filter(function (f) { return !f.querySelector("input[name]:checked"); })[0] || sets[0];
  var inputs = fs.querySelectorAll("input[name]"), inp = inputs[n - 1];
  if (!inp) return false;
  e.preventDefault();
  if (inp.type === "radio") inp.checked = true; else inp.checked = !inp.checked;
  inp.dispatchEvent(new Event("change", { bubbles: true }));
  if (inp.value === OTHER && inp.checked) { fs.querySelector(".ask-other").focus(); return true; }
  if (inp.type === "checkbox") { inp.focus(); return true; }
  var next = sets[sets.indexOf(fs) + 1];
  if (next) (next.querySelector("input[name]:checked") || next.querySelector("input[name]")).focus();
  else form.querySelector("#ask-continue").focus();
  return true;
}

// ------------------------------------------------------------ result

export function taskItem(t, onOpen) {
  var li = el("li", "ask-task");
  if (!t.exists) {
    li.classList.add("is-gone");
    li.append(el("span", "ask-task-title", t.slug), el("span", "muted small", " Removed"));
    return li;
  }
  var a = el("a", "ask-task-title", t.title);
  a.href = "#task-" + t.slug;
  a.addEventListener("click", function (e) { e.preventDefault(); onOpen(t, a); });
  var meta = el("span", "ask-task-meta");
  meta.append(el("span", "pri " + t.priority, t.priority),
              el("span", null, t.sprint ? sprintLabel(t.sprint) : "No sprint"),
              el("span", null, LANE_LABEL[t.status] || t.status));
  li.append(a, meta);
  if (t.done_when) li.append(el("p", "ask-done", t.done_when));
  return li;
}

export function resultView(v, onOpen) {
  var box = el("div", "ask-result"), r = v.result || {};
  var s = section("ask-understood", "What the assistant understood", "ask-result-h");
  s.append(el("p", null, r.understood || ""));
  box.append(s);
  if (r.answer) { s = section("", "Answer"); s.append(el("p", "ask-prose", r.answer)); box.append(s); }
  var goal = goalSections(v, v.request.project, taskItem, onOpen);
  goal.forEach(function (g) { box.append(g); });
  if (v.tasks.length && !v.plan) {
    var n = v.tasks.filter(function (t) { return t.exists; }).length;
    s = section("", n === 1 ? "Task filed" : n + " tasks filed");
    var ul = el("ul", "ask-tasks");
    v.tasks.forEach(function (t) { ul.append(taskItem(t, onOpen)); });
    s.append(ul);
    box.append(s);
  }
  if (r.instructions && r.instructions.length) {
    s = section("", "Passed to the PM");
    s.append(list(r.instructions));
    box.append(s);
  }
  if (r.assumptions && r.assumptions.length) {
    s = section("", "Assumptions");
    s.append(list(r.assumptions));
    box.append(s);
  }
  if (v.undo) box.append(undoNote(v.undo));
  box.append(nextView(v));
  return box;
}

export function undoNote(u) {
  var p = el("p", "ask-undo-note");
  p.setAttribute("role", "status");
  p.textContent = undoText(u);
  return p;
}

export function undoText(u) {
  var bits = [];
  if (u.withdrawn) bits.push("You withdrew the goal “" + u.withdrawn + "”.");
  if (u.removed.length) bits.push("Removed " + u.removed.map(function (t) { return "“" + t.title + "”"; }).join(", ") + ".");
  u.kept.forEach(function (t) { bits.push("Couldn't undo “" + t.title + "”: " + t.why + "."); });
  if (u.sprint_deleted) bits.push("Deleted the empty sprint “" + sprintText(u.sprint_deleted) + "” made for the plan.");
  return bits.join(" ");
}

export function nextView(v) {
  // A request sent straight to the PM: while it waits, its wait lines say
  // what happens (how long, when the PM last checked, whether one runs),
  // and once the PM replied the status line says so, in place of "The PM
  // reads it on its next check and replies here".
  var said = v.phase === "sent" && (isWaiting(v) && !!v.pm_session || v.pm_heard === "replied");
  if (said && !v.turns && !v.cost_usd) return document.createDocumentFragment();
  var s = section("ask-next", "What happens next");
  if (!said) s.append(el("p", null, v.next));
  if (v.turns || v.cost_usd) {
    s.append(el("p", "muted small", "Assistant: " + v.turns + " turn" + (v.turns === 1 ? "" : "s") +
                (v.cost_usd ? ", $" + Number(v.cost_usd).toFixed(2) : "")));
  }
  return s;
}

export function failureView(v) {
  var f = v.failure, box = el("div", "ask-failure");
  box.setAttribute("role", "alert");
  box.append(el("p", "ask-fail-msg", f.message), el("p", null, f.saved));
  if (f.text) {
    var d = el("details", "ask-details");
    d.open = f.reason === "malformed";
    d.append(el("summary", null, "What the assistant wrote"), el("p", "ask-prose", f.text));
    box.append(d);
  }
  if (f.detail) {
    var t = el("details", "ask-details");
    t.append(el("summary", null, "Details"), el("pre", null, f.detail));
    box.append(t);
  }
  return box;
}

export function repliesView(v) {
  var s = section("ask-replies", "The PM replied");
  v.pm_replies.forEach(function (m) {
    var p = el("p", "ask-prose", m.body);
    s.append(p, el("p", "muted small", ago(m.created)));
  });
  return s;
}

export function addComposeHint(field, input, text) {
  if (!text) return;
  var note = el("p", "muted small", text);
  note.id = "ask-compose-note";
  field.append(note);
  input.setAttribute("aria-describedby", input.getAttribute("aria-describedby") + " " + note.id);
}

export function field(label, input, id) {
  var f = el("div", "field"), l = el("label", null, label);
  l.htmlFor = id;
  input.id = id;
  f.append(l, input);
  return f;
}

// The newest requests (requests.js's rows) under the compose box: four,
// then "Show all" (on a phone this is the only list: the header has no room
// for the Requests button).
export function recentList(rows, onPick) {
  if (!rows.length) return null;
  var s = el("section", "ask-recent"), ul = el("ul");
  s.append(el("h3", null, "Your requests"));
  rows.forEach(function (r, i) {
    var b = el("button", "req-row"), li = el("li");
    b.type = "button";
    b.dataset.tone = r.phase;
    b.dataset.key = r.project + "/" + r.id;
    var heard = heardText(r);
    var meta = fillMeta(el("span", "req-meta meta-line"), ["#" + r.id, ago(r.created), heard]);
    b.append(el("span", "req-state", r.label), el("span", "req-body", r.body), meta);
    var wait = waitLines(r, true);
    if (wait) b.append(wait);
    b.addEventListener("click", function () { onPick(r); });
    li.hidden = i >= 4;
    li.append(b);
    var plan = planLine(r);
    if (plan) li.append(plan);
    ul.append(li);
  });
  s.append(ul);
  if (rows.length > 4) {
    var more = el("button", "link", "Show all " + rows.length + " requests");
    more.type = "button";
    more.addEventListener("click", function () {
      ul.querySelectorAll("li[hidden]").forEach(function (li) { li.hidden = false; });
      more.remove();
      ul.children[4].querySelector("button").focus();
    });
    s.append(more);
  }
  return s;
}
