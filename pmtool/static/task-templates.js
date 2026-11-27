// PM local board: task templates (pmtool/task_templates.py) in the forms
// that make a task.
//   - the New task dialog (create.js) gets a Template select under the
//     project; choosing one fills Detail with the template's skeleton, sets
//     Priority and Owner to its defaults and selects the skeleton's first
//     [[blank]], so typing replaces it. The request then carries `template`,
//     and the server adds the title prefix and labels (POST /api/tasks);
//   - the triage Accept form (triage-forms.js calls ui.templatePicker) gets
//     the same select; there the title prefix and labels go into its own
//     Title and Labels fields;
//   - if Detail already has text that didn't come from a template, an
//     inline prompt asks first: "Use template" puts that text in the
//     template's first blank section (as `pm task add --template --detail`
//     does), "Keep my detail" leaves it and the select as they were;
//   - changing the select with the arrow keys fills Detail but leaves focus
//     on the select (Enter then goes to the first blank), so the keys can
//     still step through the templates.
// GET /api/templates?project= on each open; both forms sit outside #board,
// so polls never touch them.
import { $, api, el, enc, feature, state, ALL } from "/core.js";
import { announce } from "/keys.js";

var BLANK = /\[\[(?! )[^\[\]\n]+\]\]/;
var HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/;

// task_templates.fill_first_blank: `text` in place of the first section
// (under a heading) that has a [[blank]]; else in place of the first blank;
// else before the body.
export function fillFirstBlank(body, text) {
  text = String(text).trim();
  if (!text) return body;
  var lines = body.split("\n"), starts = [];
  lines.forEach(function (ln, i) { if (HEADING.test(ln)) starts.push(i); });
  for (var n = 0; n < starts.length; n++) {
    var start = starts[n], end = n + 1 < starts.length ? starts[n + 1] : lines.length;
    if (BLANK.test(lines.slice(start + 1, end).join("\n"))) {
      var out = lines.slice(0, start + 1).concat(["", text], end < lines.length ? [""] : [], lines.slice(end));
      return out.join("\n").replace(/\n+$/, "") + "\n";
    }
  }
  if (BLANK.test(body)) return body.replace(BLANK, function () { return text; });
  return text + "\n\n" + body;
}

// Focus the textarea and select its first [[blank]], scrolled into view
// (measured as the height of the text before it).
export function selectFirstBlank(ta) {
  ta.focus();
  var m = BLANK.exec(ta.value);
  if (!m) { ta.setSelectionRange(0, 0); ta.scrollTop = 0; return false; }
  var full = ta.value;
  ta.value = full.slice(0, m.index);
  var h = ta.scrollHeight;
  ta.value = full;
  ta.setSelectionRange(m.index, m.index + m[0].length);
  ta.scrollTop = h > ta.clientHeight ? h - ta.clientHeight / 2 : 0;
  return true;
}

function splitLabels(s) {
  return s.split(",").map(function (x) { return x.trim(); }).filter(Boolean);
}

// A Template select wired to a form's fields.
//   o: {project, before (node the field goes in front of), idPrefix,
//       fieldClass, detail, priority, owner?, title?, labels?}
//   With `title` / `labels`, the prefix and labels are written into those
//   fields; without them the help text says the server adds them.
function picker(o) {
  var wrap = el("div", o.fieldClass + " template-field");
  var id = o.idPrefix + "template";
  var label = el("label", null, "Template");
  var sel = el("select");
  sel.id = id;
  label.htmlFor = id;
  var help = el("p", "muted small template-help");
  help.id = id + "-help";
  help.hidden = true;
  sel.setAttribute("aria-describedby", help.id);
  var ask = el("div", "template-ask");
  ask.hidden = true;
  ask.setAttribute("role", "group");
  var askText = el("p", null, "Detail already has text. Use the template and put your text in its first section?");
  askText.id = id + "-ask";
  ask.setAttribute("aria-labelledby", askText.id);
  var row = el("div", "row"), yes = el("button", null, "Use template"), no = el("button", null, "Keep my detail");
  yes.type = no.type = "button";
  row.append(yes, no);
  ask.append(askText, row);
  wrap.append(label, sel, help, ask);
  o.before.parentNode.insertBefore(wrap, o.before);

  var list = [], filled = null, current = "", pending = null, keyed = 0, seq = 0;
  var added = { prefix: "", labels: [] };

  function byName(n) { return list.filter(function (t) { return t.name === n; })[0] || null; }

  function load(project) {
    var my = ++seq;
    sel.textContent = "";
    sel.append(new Option("No template", ""));
    sel.value = current = "";
    wrap.hidden = true;
    list = [];
    api("GET", "/api/templates?project=" + enc(project || "")).then(function (d) {
      if (my !== seq) return;
      list = (d && d.templates) || [];
      list.forEach(function (t) { sel.append(new Option(t.name, t.name)); });
      wrap.hidden = !list.length;
    }, function () { /* no templates: the field stays hidden */ });
  }

  function describe(t) {
    help.textContent = "";
    help.hidden = !t;
    if (!t) return;
    var bits = [t.description.replace(/\.?$/, ".")];
    if (!o.title && t.title_prefix) bits.push("The title gets “" + t.title_prefix + "” in front.");
    if (!o.labels && t.labels.length) bits.push("Adds label" + (t.labels.length > 1 ? "s " : " ") + t.labels.join(", ") + ".");
    bits.push("Fill in each [[blank]]; the PM checks the Done when section before starting a worker.");
    help.textContent = bits.join(" ");
  }

  // The previous template's prefix and labels out of Title and Labels, the
  // new one's in.
  function swapExtras(t) {
    if (o.title) {
      var v = o.title.value;
      if (added.prefix && v.indexOf(added.prefix + " ") === 0) v = v.slice(added.prefix.length + 1);
      added.prefix = "";
      var p = t && t.title_prefix;
      if (p && v.toLowerCase().indexOf(p.toLowerCase()) !== 0) { v = p + " " + v; added.prefix = p; }
      o.title.value = v;
    }
    if (o.labels) {
      var mine = splitLabels(o.labels.value).filter(function (x) { return added.labels.indexOf(x) < 0; });
      added.labels = [];
      ((t && t.labels) || []).forEach(function (x) {
        if (mine.indexOf(x) < 0) { mine.push(x); added.labels.push(x); }
      });
      o.labels.value = mine.join(", ");
    }
  }

  function use(t, keepText, moveFocus) {
    hideAsk();
    current = t ? t.name : "";
    sel.value = current;
    var text = keepText || "";
    if (t) {
      o.detail.value = text ? fillFirstBlank(t.body, text) : t.body;
      filled = o.detail.value;
      // The template's defaults; the New task form's own when it has none.
      if (t.priority) o.priority.value = t.priority;
      else if (o.owner) o.priority.value = "P1";
      if (o.owner) o.owner.value = t.owner || "pm";
    } else if (filled !== null && o.detail.value === filled) {
      o.detail.value = "";
      filled = null;
    }
    swapExtras(t);
    describe(t);
    o.detail.dispatchEvent(new Event("input", { bubbles: true }));
    if (!t) { announce("No template"); return; }
    if (moveFocus) {
      var blank = selectFirstBlank(o.detail);
      announce("Template " + t.name + ": Detail filled in" + (blank ? "; its first blank is selected" : ""));
    } else {
      announce("Template " + t.name + ": Detail filled in. Press Enter to go to its first blank.");
    }
  }

  function showAsk(t, moveFocus) {
    pending = { t: t, focus: moveFocus };
    ask.hidden = false;
    yes.focus();
  }

  function hideAsk() {
    pending = null;
    ask.hidden = true;
  }

  function keep() {
    hideAsk();
    sel.value = current;
    sel.focus();
    announce("Kept your detail");
  }

  sel.addEventListener("keydown", function (e) {
    if (/^(Arrow|Home$|End$|Page)/.test(e.key) || e.key.length === 1) keyed = Date.now();
    if (e.key === "Enter" && current && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      selectFirstBlank(o.detail);
    }
  });
  sel.addEventListener("change", function () {
    var t = byName(sel.value), byKeys = Date.now() - keyed < 400;
    var mine = o.detail.value.trim() && o.detail.value !== filled;
    if (t && mine) { showAsk(t, !byKeys); return; }
    use(t, "", !byKeys);
  });
  yes.addEventListener("click", function () {
    var p = pending;
    if (p) use(p.t, o.detail.value, true);
  });
  no.addEventListener("click", keep);
  ask.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); keep(); }
  });

  load(o.project);
  return {
    load: load,
    reset: function (project) { filled = null; added = { prefix: "", labels: [] }; hideAsk(); describe(null); load(project); },
    name: function () { return current; },
    // Whether Detail is still the untouched skeleton.
    pristine: function () { return filled !== null && o.detail.value === filled; }
  };
}

// ------------------------------------------------------------ New task

var create = null;

function createProject() {
  return state.project !== ALL ? state.project : $("create-project").value;
}

function bindTemplates() {
  var dialog = $("create"), before = $("create-title") && $("create-title").closest(".field");
  if (!dialog || !before) return;
  create = picker({
    project: null, before: before, idPrefix: "create-", fieldClass: "field",
    detail: $("create-detail"), priority: $("create-priority"), owner: $("create-owner")
  });
  // create.js opens it with showModal(): start each open with no template.
  new MutationObserver(function () {
    if (dialog.open) create.reset(createProject());
  }).observe(dialog, { attributes: true, attributeFilter: ["open"] });
  $("create-project").addEventListener("change", function () {
    if (create.name() && create.pristine()) $("create-detail").value = "";
    create.reset(createProject());
  });
}

// create.js's body(): more request fields.
function createFields() {
  return create && create.name() ? { template: create.name() } : {};
}

// create.js's dirty(): an untouched skeleton is nothing to discard.
function createPristine() {
  return !!(create && create.pristine());
}

// triage-forms.js's Accept form.
function templatePicker(o) {
  return picker(Object.assign({ idPrefix: "triage-f-", fieldClass: "triage-field" }, o));
}

feature({ name: "task-templates", order: 350, bind: bindTemplates,
  ui: { createFields: createFields, createPristine: createPristine, templatePicker: templatePicker } });
