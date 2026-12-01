// PM local board, knowledge base: the forms, in one centred <dialog>
// (the board's dialog look: .sheet-head, .field, the primary button last).
//   - New entry / Edit entry: kind (problem or page), title, slug (new
//     only; made from the title until you change it), the diagnosis or
//     summary, the page or notes, tags;
//   - Add attempt: the change, why, what it should do (written before
//     checking), files, the task and commit it came from, and optionally
//     its outcome and what was observed;
//   - Record outcome / Correct outcome: worked, failed, mixed or unknown and
//     the evidence. A correction is a new outcome: the first one stays;
//   - Confirm / Refute a claimed outcome: what you saw (an observation).
// What you type is stored as typed (the board is your path). Esc or Cancel
// with changes asks first; focus goes back to the button that opened it.
// Ctrl+Enter (Cmd+Enter) saves. A helper module (no mount).
import { $, el, state } from "/core.js";
import { slugify } from "/create.js";

var dlg = null, cur = null, uid = 0;

function build() {
  dlg = el("dialog", "kb-dialog");
  dlg.id = "kb-dialog";
  dlg.dataset.plugin = "kb";
  dlg.setAttribute("aria-labelledby", "kb-dialog-h");
  dlg.addEventListener("cancel", function (e) { if (dirty()) { e.preventDefault(); confirmDiscard(); } });
  dlg.addEventListener("close", function () {
    var c = cur;
    cur = null;
    if (c && c.opener && c.opener.isConnected) c.opener.focus();
    else if (c && c.fallback) c.fallback();
  });
  document.body.append(dlg);
}

function dirty() {
  return !!cur && cur.inputs.some(function (f) { return value(f) !== f.initial; });
}

function value(f) {
  if (f.spec.type === "radio") {
    var on = f.node.querySelector("input:checked");
    return on ? on.value : "";
  }
  return f.node.value;
}

function confirmDiscard() {
  var box = cur.confirm;
  box.hidden = false;
  box.querySelector("button").focus();
}

function field(spec) {
  var id = "kb-f-" + (++uid), wrap = el("div", "field"), node;
  var help = spec.help ? el("p", "muted small kb-help", spec.help) : null;
  if (help) help.id = id + "-help";
  if (spec.type === "radio") {
    node = el("fieldset", "kb-radios");
    node.append(el("legend", "field-label", spec.label));
    spec.options.forEach(function (o) {
      var l = el("label", "kb-radio"), r = el("input");
      r.type = "radio";
      r.name = id;
      r.value = o[0];
      r.checked = o[0] === (spec.value || "");
      l.append(r, " " + o[1]);
      node.append(l);
    });
    wrap.append(node);
  } else {
    node = el(spec.type === "area" ? "textarea" : spec.type === "select" ? "select" : "input");
    node.id = id;
    if (spec.type === "area") node.rows = spec.rows || 4;
    else if (spec.type === "select") {
      spec.options.forEach(function (o) { var op = el("option", null, o[1]); op.value = o[0]; node.append(op); });
    } else node.type = "text";
    if (spec.mono) node.classList.add("mono");
    if (spec.list) node.setAttribute("list", spec.list);
    node.autocomplete = "off";
    if (spec.type !== "select") node.spellcheck = !spec.mono;
    node.value = spec.value || "";
    if (spec.required) node.setAttribute("aria-required", "true");
    var lab = el("label", null, spec.label);
    lab.htmlFor = id;
    wrap.append(lab, node);
  }
  if (help) { wrap.append(help); node.setAttribute("aria-describedby", id + "-help"); }
  var err = el("p", "field-error");
  err.hidden = true;
  wrap.append(err);
  return { spec: spec, node: node, wrap: wrap, err: err, initial: "" };
}

// spec: {title, intro?, fields: [{name, label, type?, value?, help?,
// required?, options?, rows?, mono?, list?}], submit, save(values) ->
// promise, wire?(fields), fallback?()}. done(result) after a save.
function open(spec, done) {
  if (!dlg) build();
  var form = el("form", "sheet kb-form");
  form.noValidate = true;
  var head = el("div", "sheet-head"), h = el("h2", null, spec.title);
  h.id = "kb-dialog-h";
  var x = el("button", "icon", "×");
  x.type = "button";
  x.setAttribute("aria-label", "Close");
  head.append(h, x);
  form.append(head);
  if (spec.intro) form.append(el("p", "muted small", spec.intro));
  var fields = spec.fields.map(field);
  fields.forEach(function (f) { form.append(f.wrap); f.initial = value(f); });
  var error = el("p", "error kb-form-error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  var confirm = el("div", "kb-confirm");
  confirm.hidden = true;
  var keep = el("button", null, "Keep editing"), drop = el("button", null, "Discard");
  keep.type = drop.type = "button";
  confirm.append(el("p", null, "Discard what you typed?"), keep, drop);
  var cancel = el("button", null, "Cancel"), save = el("button", "primary", spec.submit);
  cancel.type = "button";
  save.type = "submit";
  var acts = el("div", "row kb-form-actions");
  acts.append(cancel, save);
  form.append(error, confirm, acts);
  dlg.replaceChildren(form);
  var by = {};
  fields.forEach(function (f) { by[f.spec.name] = f; });
  cur = { inputs: fields, confirm: confirm, opener: document.activeElement, fallback: spec.fallback };

  function close() { if (dlg.open) dlg.close(); }
  function ask() { if (dirty()) confirmDiscard(); else close(); }
  x.addEventListener("click", ask);
  cancel.addEventListener("click", ask);
  keep.addEventListener("click", function () { confirm.hidden = true; (fields[0].node.querySelector("input") || fields[0].node).focus(); });
  drop.addEventListener("click", close);
  form.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); }
  });
  var busy = false;
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    // One request at a time: a double click or a second Ctrl+Enter while
    // the first is in flight sends nothing more.
    if (busy) return;
    error.hidden = true;
    var vals = {}, bad = null;
    fields.forEach(function (f) {
      var v = value(f).trim();
      vals[f.spec.name] = v;
      var missing = f.spec.required && !v;
      f.err.hidden = !missing;
      f.err.textContent = missing ? f.spec.label + " is needed" : "";
      if (f.spec.type !== "radio") f.node.setAttribute("aria-invalid", missing ? "true" : "false");
      if (missing && !bad) bad = f;
    });
    if (bad) { (bad.node.querySelector("input") || bad.node).focus(); return; }
    busy = save.disabled = true;
    form.setAttribute("aria-busy", "true");
    function idle() { busy = save.disabled = false; form.removeAttribute("aria-busy"); }
    spec.save(vals).then(function (res) {
      idle();
      cur.opener = cur.fallback = null; // the view focuses what changed
      close();
      if (done) done(res);
    }, function (err) {
      idle();
      error.textContent = "Couldn't save: " + (err.message || err);
      error.hidden = false;
    });
  });
  if (spec.wire) spec.wire(by);
  if (!dlg.open) { if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", ""); }
  var first = fields[0].node;
  (first.querySelector ? first.querySelector("input:checked, input") || first : first).focus();
}

function tags(s) { return s.split(/[,\n]/).map(function (t) { return t.trim(); }).filter(Boolean); }

function focusTitle() { var h = $("kb-entry-title"); if (h) h.focus(); }

// New entry (entry null) or Edit entry.
export function openEntryForm(ctx, entry, done) {
  var e = entry || { kind: "problem", title: "", summary: "", body: "", tags: [] };
  var fields = [
    { name: "kind", label: "Kind", type: "radio", value: e.kind,
      options: [["problem", "Problem: something that keeps coming back"], ["page", "Page: how the project works, a convention"]] },
    { name: "title", label: "Title", value: e.title, required: true },
    { name: "summary", label: "Diagnosis", type: "area", rows: 4, value: e.summary,
      help: "For a problem, the root cause as far as it is known; for a page, a one-paragraph summary." },
    { name: "body", label: "Notes or page", type: "area", rows: 8, value: e.body,
      help: "Plain text. A blank line starts a paragraph; ``` fences a code block; - starts a list." },
    { name: "tags", label: "Tags", value: e.tags.join(", "), help: "Comma-separated, such as git, tests, merge." }
  ];
  if (!entry) {
    fields.splice(2, 0, { name: "slug", label: "Slug", mono: true,
      help: "Made from the title; you can change it. Lowercase letters, digits and dashes." });
  }
  open({
    title: entry ? "Edit " + entry.title : "New knowledge base entry",
    intro: entry ? null : "Agents read entries before they work on matching tasks. Attempts are added to a problem after it exists.",
    fields: fields, submit: entry ? "Save changes" : "Add entry", fallback: focusTitle,
    wire: function (by) {
      if (!by.slug) return;
      var touched = false;
      by.slug.node.addEventListener("input", function () { touched = true; });
      by.title.node.addEventListener("input", function () {
        if (!touched) by.slug.node.value = slugify(by.title.node.value);
      });
    },
    save: function (v) {
      var body = { kind: v.kind || "problem", title: v.title, summary: v.summary, body: v.body, tags: tags(v.tags) };
      if (entry) return ctx.api("PUT", ctx.board.enc(entry.slug), body);
      body.slug = v.slug || slugify(v.title);
      return ctx.api("POST", "", body);
    }
  }, done);
}

var STATUSES = [["worked", "Worked"], ["failed", "Failed"], ["mixed", "Mixed: some of it"],
                ["unknown", "Unknown: couldn't tell"]];

function taskList(project) {
  var id = "kb-tasks-" + project.replace(/[^a-z0-9-]/gi, "");
  var dl = $(id);
  if (!dl) { dl = el("datalist"); dl.id = id; document.body.append(dl); }
  dl.replaceChildren.apply(dl, state.tasks.filter(function (t) { return t.project === project; }).map(function (t) {
    var o = el("option", null, t.title || t.slug);
    o.value = t.slug;
    return o;
  }));
  return id;
}

// Add attempt to `entry` (a problem).
export function openAttemptForm(ctx, entry, done) {
  open({
    title: "Add attempt to " + entry.title,
    intro: "An attempt is a change that was made: what it was, why, and what it should do. Write the prediction before you check.",
    fields: [
      { name: "change", label: "Change", type: "area", rows: 4, required: true, help: "What was changed." },
      { name: "rationale", label: "Why", type: "area", rows: 3, help: "Why this should fix it." },
      { name: "predicted", label: "Predicted", type: "area", rows: 3,
        help: "What it should do, checkably: for example, test_merge passes 20 of 20 runs." },
      { name: "files", label: "Files", mono: true, help: "Comma-separated paths it touched." },
      { name: "task", label: "Task", mono: true, list: taskList(ctx.project), help: "The task it was done for (a slug), if any." },
      { name: "commit", label: "Commit", mono: true, help: "Its commit hash, if any." },
      { name: "outcome", label: "Outcome", type: "select",
        options: [["", "Not checked yet"]].concat(STATUSES) },
      { name: "observed", label: "Observed", type: "area", rows: 3,
        help: "With an outcome: what it actually did, with evidence (the command and its result)." },
      { name: "observer", label: "Who will observe it",
        help: "With an outcome it is your claim until someone else sees it hold: for example, QA: qa-sprint-20." }
    ],
    submit: "Add attempt", fallback: focusTitle,
    save: function (v) {
      var body = { change: v.change, rationale: v.rationale, predicted: v.predicted, files: tags(v.files) };
      if (v.task) body.task = v.task;
      if (v.commit) body.commit = v.commit;
      if (v.outcome) { body.outcome = v.outcome; body.observed = v.observed; if (v.observer) body.observer = v.observer; }
      return ctx.api("POST", ctx.board.enc(entry.slug) + "/attempts", body);
    }
  }, done);
}

// The outcome of attempt `a`: mode "record" (its first), "correct", or for
// a claim that waits "confirm" (what you saw matches it) or "refute" (it
// didn't hold). Every mode after the first adds an outcome that corrects
// the current one, which stays. Yours, from the board, is an observation.
export function openOutcomeForm(ctx, entry, a, mode, done) {
  if (mode === true) mode = "correct";
  else if (!mode) mode = "record";
  var cur = a.outcome ? a.outcome.status : "", obs = mode === "confirm" || mode === "refute";
  var word = (STATUSES.filter(function (s) { return s[0] === cur; })[0] || ["", cur])[1].split(":")[0].toLowerCase();
  var titles = { record: "Record the outcome of attempt ", correct: "Correct the outcome of attempt ",
                 confirm: "Confirm attempt ", refute: "Refute attempt " };
  var intros = {
    record: "What did attempt " + a.seq + " do? Outcomes are kept as written; a mistake is fixed with a correction.",
    correct: "The outcome recorded first stays and is shown; yours is added under it and becomes the current one.",
    confirm: "Attempt " + a.seq + " is claimed to have " + word + " by whoever made or merged it, from its own tests. " +
             "Confirm it only if you saw it hold yourself: yours is recorded as an observation, and the claim stays.",
    refute: "Attempt " + a.seq + " is claimed to have " + word + ". Say what you saw instead: yours is recorded as an " +
            "observation, under the claim, and becomes the current outcome."
  };
  var fields = [];
  if (mode !== "confirm") {
    fields.push({ name: "status", label: mode === "refute" ? "What you saw" : "Outcome", type: "radio", required: true,
                  options: mode === "refute" ? STATUSES.filter(function (s) { return s[0] !== cur; }) : STATUSES });
  }
  fields.push({ name: "observed", label: obs ? "What you saw, and where" : "Observed", type: "area", rows: 4, required: obs,
                help: obs ? "For example: ran the merge twice on the board, both kept the lock; or the page at 390 px still overflows."
                  : "What it actually did, with evidence: the test command and its result, a merge, a log line." });
  open({
    title: titles[mode] + a.seq, intro: intros[mode], fields: fields,
    submit: { record: "Record outcome", correct: "Add correction", confirm: "Confirm", refute: "Refute" }[mode],
    fallback: focusTitle,
    save: function (v) {
      return ctx.api("POST", ctx.board.enc(entry.slug) + "/attempts/" + a.seq + "/outcome",
                     { status: mode === "confirm" ? cur : v.status, observed: v.observed, correct: mode !== "record" });
    }
  }, done);
}
