// PM local board: the Triage page's actions (triage.js), in the item pane:
//   - Accept: a small form prefilled from the item (title, priority, sprint:
//     none by default, labels, parent, slug, detail); Enter creates the task;
//   - Decline: asks for the reason; Enter declines;
//   - Duplicate: the task picker from the task-relations feature
//     (relation-picker.js), over the item's project's tasks;
//   - Snooze: 1 hour, tomorrow 9:00, until the next planned sprint starts
//     (when there is one), or a date;
//   - Reopen / Wake now: straight away.
// Esc or Cancel closes a form and puts focus back on its button. While a
// form is open the pane isn't rebuilt by polls (formOpen()), so typed text
// survives. POST /api/triage/<project>/<id>/<action>; the board acts as you.
import { $, PRIORITIES, api, el, enc, errorText, feature, state, ui } from "/core.js";
import { announce } from "/keys.js";
import { sprintLabel, sprintText } from "/sprint-label.js";
import { closePicker, openPicker, pickerOpen } from "/relation-picker.js";
import { decided, isOpen, nextSprintOf } from "/triage.js";

var open = null; // {name, item, slot, opener, box}
var seq = 0;

export function formOpen() {
  if (!open) return false;
  if (open.name === "duplicate" && !pickerOpen()) { open = null; return false; }
  return true;
}

export function closeForm(focusBack) {
  if (!open) return;
  var o = open;
  open = null;
  if (o.name === "duplicate") closePicker(false);
  if (o.box) o.box.remove();
  if (focusBack && o.opener && o.opener.isConnected) o.opener.focus();
}

function path(it, action) {
  return "/api/triage/" + enc(it.project) + "/" + it.id + "/" + action;
}

function post(it, action, body, form) {
  var my = ++seq;
  if (form) form.setAttribute("aria-busy", "true");
  return api("POST", path(it, action), body).then(function (res) {
    if (my !== seq) return res;
    var o = open;
    open = null;
    if (o && o.box) o.box.remove();
    return res;
  }, function (err) {
    if (form) {
      form.removeAttribute("aria-busy");
      var msg = form.querySelector(".triage-error");
      msg.textContent = err.message;
      msg.hidden = false;
      form.querySelectorAll("[aria-invalid]").forEach(function (n) { n.removeAttribute("aria-invalid"); });
      var bad = err.field && form.querySelector('[name="' + err.field + '"]');
      if (bad) { bad.setAttribute("aria-invalid", "true"); bad.focus(); }
    } else announce(errorText("Couldn’t update “" + it.title + "”: ", err));
    throw err;
  });
}

function field(form, label, input, help) {
  var id = "triage-f-" + input.name, wrap = el("div", "triage-field"), l = el("label", null, label);
  input.id = id;
  l.htmlFor = id;
  wrap.append(l, input);
  if (help) {
    var h = el("p", "muted small", help);
    h.id = id + "-help";
    input.setAttribute("aria-describedby", h.id);
    wrap.append(h);
  }
  form.append(wrap);
  return input;
}

function input(name, value, type) {
  var n = el(type === "textarea" ? "textarea" : "input");
  n.name = name;
  if (type !== "textarea") { n.type = "text"; n.autocomplete = "off"; n.spellcheck = false; }
  n.value = value || "";
  return n;
}

function select(name, options, value) {
  var s = el("select");
  s.name = name;
  options.forEach(function (o) { s.append(new Option(o[1], o[0])); });
  s.value = value;
  return s;
}

function buttons(form, label) {
  var row = el("div", "triage-form-actions"), ok = el("button", "primary", label), no = el("button", null, "Cancel");
  ok.type = "submit";
  no.type = "button";
  no.addEventListener("click", function () { closeForm(true); });
  var err = el("p", "triage-error");
  err.setAttribute("role", "alert");
  err.hidden = true;
  row.append(no, ok); // primary last
  form.append(err, row);
}

function shell(name, it, slot, opener, title) {
  closeForm(false);
  var form = el("form", "triage-form");
  form.noValidate = true;
  form.setAttribute("aria-label", title);
  form.append(el("h4", null, title));
  form.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeForm(true); }
    else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); }
  });
  open = { name: name, item: it, slot: slot, opener: opener, box: form };
  slot.append(form);
  return form;
}

function accept(it, slot, opener) {
  var form = shell("accept", it, slot, opener, "Accept as a task");
  var title = field(form, "Title", input("title", it.title));
  var row = el("div", "triage-form-row");
  form.append(row);
  var pri = field(row, "Priority", select("priority", PRIORITIES.map(function (p) { return [p, p]; }), it.suggested_priority || "P2"));
  var sprint = field(row, "Sprint", select("sprint", [["", "No sprint (the PM plans it)"]], ""));
  api("GET", "/api/sprints?project=" + enc(it.project)).then(function (d) {
    (d.sprints || []).filter(function (s) { return s.status !== "closed"; }).forEach(function (s) {
      sprint.append(new Option(s.name + (s.status === "active" ? " (active)" : ""), s.name));
    });
  }, function () { /* the default (no sprint) still works */ });
  var labels = field(form, "Labels", input("labels", it.labels.join(", ")), "Comma-separated. “triaged” is added.");
  var row2 = el("div", "triage-form-row");
  form.append(row2);
  var parent = field(row2, "Parent task (optional)", input("parent", ""), "A task’s slug, to make this a sub-task.");
  var dl = el("datalist");
  dl.id = "triage-parents";
  state.tasks.filter(function (t) { return t.project === it.project && !t.parent; }).slice(0, 200).forEach(function (t) {
    dl.append(new Option(t.title, t.slug));
  });
  parent.setAttribute("list", dl.id);
  row2.append(dl);
  var slug = field(row2, "Slug (optional)", input("slug", ""), "Made from the title when empty.");
  var detail = field(form, "Detail", input("detail", it.detail, "textarea"));
  detail.rows = 4;
  if (ui.templatePicker) { // task-templates.js: a Template select above Title
    ui.templatePicker({ project: it.project, before: title.parentNode, detail: detail, priority: pri, title: title, labels: labels });
  }
  buttons(form, "Create task");
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var body = { title: title.value, priority: pri.value, sprint: sprint.value, detail: detail.value,
                 labels: labels.value.split(",").map(function (s) { return s.trim(); }).filter(Boolean),
                 parent: parent.value.trim(), slug: slug.value.trim() };
    post(it, "accept", body, form).then(function (res) {
      decided(it, "Accepted “" + it.title + "” as task " + res.task.slug +
              (res.task.sprint ? " in " + sprintText(res.task.sprint) : ", not in a sprint yet"));
    }, function () {});
  });
  title.focus();
  title.select();
}

function decline(it, slot, opener) {
  var form = shell("decline", it, slot, opener, "Decline");
  var reason = field(form, "Why decline it?", input("reason", ""), "Required. The PM and workers see it.");
  reason.required = true;
  buttons(form, "Decline");
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    post(it, "decline", { reason: reason.value }, form).then(function () {
      decided(it, "Declined “" + it.title + "”");
    }, function () {});
  });
  reason.focus();
}

function snooze(it, slot, opener) {
  var form = shell("snooze", it, slot, opener, "Snooze");
  var opts = el("div", "triage-snooze");
  opts.setAttribute("role", "group");
  opts.setAttribute("aria-label", "Snooze for");
  var choices = [["1h", "For 1 hour", "for 1 hour"], ["tomorrow", "Until tomorrow, 9:00", "until tomorrow, 9:00"]];
  var sp = nextSprintOf(it.project);
  if (sp) choices.push(["next-sprint", "Until " + sprintLabel(sp, true) + " starts", "until " + sprintLabel(sp, true) + " starts"]);
  choices.forEach(function (c) {
    var b = el("button", null, c[1]);
    b.type = "button";
    b.addEventListener("click", function () { go(c[0], c[2]); });
    opts.append(b);
  });
  form.append(opts);
  var date = field(form, "Or a date (9:00 that day)", input("until", ""));
  date.type = "date";
  buttons(form, "Snooze");
  function go(until, text) {
    post(it, "snooze", { until: until }, form).then(function () {
      decided(it, "Snoozed “" + it.title + "” " + text);
    }, function () {});
  }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    if (!date.value) {
      var msg = form.querySelector(".triage-error");
      msg.textContent = "Pick a date, or one of the choices above.";
      msg.hidden = false;
      date.setAttribute("aria-invalid", "true");
      date.focus();
      return;
    }
    go(date.value, "until " + date.value);
  });
  opts.querySelector("button").focus();
}

function duplicate(it, slot, opener) {
  closeForm(false);
  open = { name: "duplicate", item: it, slot: slot, opener: opener, box: null };
  openPicker(slot, opener, "Duplicate of which task?", function () {
    return state.tasks.filter(function (t) { return t.project === it.project; });
  }, function (t) {
    open = null;
    post(it, "duplicate", { task: t.slug }).then(function (res) {
      decided(it, "Marked “" + it.title + "” as a duplicate of " + (t.title || t.slug) +
              (res.comment ? "; its detail was added there as a comment" : ""));
    }, function () {});
  });
}

function reopen(it) {
  post(it, "reopen", {}).then(function () {
    decided(it, (it.status === "snoozed" ? "Woke “" : "Reopened “") + it.title + "”");
  }, function () {});
}

// name: accept, decline, duplicate, snooze or reopen.
export function startAction(name, it, slot, opener) {
  if (!slot) return;
  if (name === "reopen") { reopen(it); return; }
  if (!isOpen(it)) return;
  if (open && open.name === name && open.item.id === it.id && formOpen()) {
    var first = open.box && open.box.querySelector("input, select, textarea, button");
    if (first) first.focus();
    return;
  }
  ({ accept: accept, decline: decline, duplicate: duplicate, snooze: snooze })[name](it, slot, opener || $("triage-title"));
}

feature({ name: "triage-forms", order: 321 });
