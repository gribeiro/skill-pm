// PM local board: one Needs you item's question, answered in place
// (needs.js opens it under its row). The request question form's markup
// and look (ask-view.js, css/200-ask.css): one fieldset per question, a
// radio (or checkbox) per choice with its one-line description, the
// recommended one first, a box for your own words where a choice asks for
// them and on "Other". Number keys pick the n-th choice of the question
// that has focus, Enter sends, Esc closes it. Under the choices it says
// what will happen ("The PM merges it.") before you send; a choice that
// throws work away asks you to confirm first. What you picked and typed is
// kept per item across polls until it is sent. Your answer also takes
// images (needs-images.js) on a task's question, a squad lead's round and
// the assistant's questions on a request: Send waits for them.
import { el, errorText, feature, state, ui } from "/core.js";
import { OTHER } from "/ask-view.js";
import { sendAnswer } from "/needs-ask-data.js";
import { imageControl } from "/needs-images.js";
import { skillAnswerForm } from "/skill-answer.js";
import { KEEP_NO_IMAGES } from "/needs-images-data.js";

// The items whose answer takes images: a task's, a squad round's and a
// request's (never a setup's: it is done in a terminal, not answered).
var IMAGE_KINDS = { ask: 1, review: 1, blocked: 1, escalation: 1, yours: 1, squad: 1, request: 1 };

var drafts = {}; // item key -> {sel: {qi: [values]}, text: {"qi/value": text}}
var seq = 0;
// Kept for the tab's session too, so a reload keeps them (as the images,
// which are drafts on the server).
var SAVED = "pm-needs-drafts";
try { drafts = JSON.parse(window.sessionStorage.getItem(SAVED) || "{}") || {}; } catch (e) { drafts = {}; }
function save() { try { window.sessionStorage.setItem(SAVED, JSON.stringify(drafts)); } catch (e) { /* ignore */ } }

function draftOf(item) { return drafts[item.key] || (drafts[item.key] = { sel: {}, text: {} }); }
export function dropDraft(key) { delete drafts[key]; save(); }

function optionsOf(q) { return q.options.filter(function (o) { return !o.open; }); }

// The form for `item`; on: {openTask(item, from), sent(answer, item), close()}.
export function askForm(item, on) {
  if (item.kind === "skill") {
    var draft = draftOf({ key: item.key + "@" + item.ask_id });
    return skillAnswerForm(item, on, draft.text, save, function () {
      dropDraft(item.key + "@" + item.ask_id);
    });
  }
  var form = el("form", "ask-q-form needs-ask-form"), d = draftOf(item), id = "nq" + (++seq);
  form.noValidate = true;
  form.dataset.key = item.key;
  // One question: its row already says it, so its legend is for screen
  // readers only (it still names the group of choices).
  if (item.questions.length === 1) form.classList.add("needs-one");
  if (item.context) form.append(el("p", "needs-context", item.context));
  var shots = ui.questionImages && ui.questionImages(item); // question-images.js
  if (shots) form.append(shots);
  item.questions.forEach(function (q, i) { form.append(fieldset(item, q, i, id, d)); });
  var pics = IMAGE_KINDS[item.kind] && !item.read_only ?
    imageControl({ project: item.project || state.project, key: item.key, zone: form }) : null;
  if (pics) form.append(pics.node);
  var said = el("p", "needs-said");
  said.id = id + "-said";
  var err = el("p", "field-error");
  err.setAttribute("role", "alert");
  err.hidden = true;
  var confirm = el("div", "needs-confirm");
  confirm.hidden = true;
  var row = el("div", "row needs-actions");
  var look = item.questions[0].options.filter(function (o) { return o.open; })[0];
  if (item.task) {
    var open = el("button", "needs-open", look ? look.label : "Open the task");
    open.type = "button";
    if (look) open.title = look.description;
    open.addEventListener("click", function () { on.openTask(item, open); });
    row.append(open);
  }
  var n = Math.min(9, Math.max.apply(null, item.questions.map(function (q) { return optionsOf(q).length + (q.other ? 1 : 0); })));
  var hint = el("span", "muted small needs-hint");
  hint.append(el("kbd", null, "1"), "–", el("kbd", null, String(n)), " to pick, ", el("kbd", null, "Enter"), " to send");
  var go = el("button", "primary needs-send", "Send answer");
  go.type = "submit";
  go.setAttribute("aria-describedby", said.id); // "Send answer, The PM merges it."
  row.append(hint, go);
  form.append(said, err, confirm, row);
  var sending = false;
  function syncGo() {
    var wait = !!pics && pics.busy(), text = wait ? "Adding images…" : "Send answer";
    if (go.textContent !== text) go.textContent = text;
    go.disabled = wait || sending;
  }
  if (pics) pics.onChange(syncGo);

  function chosen() {
    var q = item.questions[0], v = (d.sel[0] || [])[0];
    if (item.questions.length !== 1 || !v) return null;
    return v === OTHER ? { label: "Other", said: item.other_said, other: true } :
      q.options.filter(function (o) { return o.label === v; })[0] || null;
  }
  function sync() {
    form.querySelectorAll(".needs-opt-text:not(.needs-opt-other)").forEach(function (box) {
      box.hidden = !box.previousSibling.querySelector("input").checked;
    });
    var c = chosen(), all = item.questions.every(function (q, i) { return (d.sel[i] || []).length; });
    var text = c ? c.said : all ? item.other_said : "Pick a choice. Nothing is sent until you press Send answer.";
    if (said.textContent !== text) said.textContent = text;
    said.dataset.ready = c || all ? "1" : "";
  }
  function read() {
    var out = [], missing = -1;
    item.questions.forEach(function (q, i) {
      var sel = (d.sel[i] || []).slice(), other = "";
      sel.forEach(function (v) { if (d.text[i + "/" + v]) other = d.text[i + "/" + v].trim(); });
      var picked = sel.filter(function (v) { return v !== OTHER; });
      if (!picked.length && !other && missing < 0) missing = i;
      out.push({ selected: picked, other: other });
    });
    return { answers: out, missing: missing };
  }
  function fail(text, focus) {
    err.textContent = text;
    err.hidden = false;
    if (focus) focus.focus();
  }
  function send(sure) {
    var got = read();
    if (got.missing >= 0) {
      var fs = form.querySelectorAll("fieldset.ask-q")[got.missing];
      return fail("Pick an answer for “" + item.questions[got.missing].question + "”, or write your own.", fs.querySelector("input"));
    }
    var c = chosen();
    if (c && c.text === "required" && !got.answers[0].other) {
      return fail("“" + c.label + "” needs your words: write them in the box.", form.querySelector('.needs-opt-text:not([hidden]) input'));
    }
    var ids = pics ? pics.ids() : [];
    if (pics && pics.busy()) return;
    if (c && c.keep && ids.length) return fail(KEEP_NO_IMAGES, pics.node.querySelector(".img-remove") || go);
    if (c && c.confirm && !sure) return ask(c);
    err.hidden = true;
    sending = true;
    go.disabled = true;
    sendAnswer(item, got.answers, sure, ids).then(function (res) {
      dropDraft(item.key);
      if (pics) pics.sent();
      on.sent(res, item);
    }, function (x) {
      sending = false;
      syncGo();
      if (pics) pics.refresh();
      confirm.hidden = true;
      row.hidden = false;
      fail(errorText("Couldn't send your answer: ", x), go);
    });
  }
  function ask(c) {
    confirm.replaceChildren();
    var p = el("p", "needs-confirm-text", c.confirm);
    var keep = el("button", null, "Keep the work"), drop = el("button", "danger", c.label);
    keep.type = drop.type = "button";
    keep.addEventListener("click", function () { confirm.hidden = true; row.hidden = false; go.focus(); });
    drop.addEventListener("click", function () { send(true); });
    var acts = el("div", "row needs-actions");
    acts.append(keep, drop);
    confirm.append(p, acts);
    confirm.hidden = false;
    row.hidden = true;
    keep.focus();
  }
  form.addEventListener("change", function (e) {
    var inp = e.target;
    if (inp.name && inp.name.indexOf(id + "-") === 0) {
      var i = Number(inp.name.split("-")[1]);
      d.sel[i] = Array.prototype.filter.call(form.querySelectorAll('input[name="' + inp.name + '"]'), function (x) { return x.checked; })
        .map(function (x) { return x.value; });
      save();
    }
    err.hidden = true;
    sync();
  });
  form.addEventListener("input", function (e) {
    var box = e.target;
    if (!box.dataset.for) return;
    d.text[box.dataset.for] = box.value;
    save();
    var radio = box.parentNode.previousSibling.querySelector("input");
    if (box.value.trim() && radio && !radio.checked) { radio.checked = true; radio.dispatchEvent(new Event("change", { bubbles: true })); }
  });
  form.addEventListener("keydown", function (e) { onKey(form, e, on); });
  form.addEventListener("submit", function (e) { e.preventDefault(); send(false); });
  sync();
  form.pick = function (n) { return pickN(form, form.querySelector("fieldset.ask-q"), n); };
  return form;
}

function fieldset(item, q, i, id, d) {
  var fs = el("fieldset", "ask-q"), lg = el("legend");
  fs.dataset.q = i;
  lg.append(el("span", "ask-q-head", q.header), el("span", "ask-q-text", q.question));
  fs.append(lg);
  if (q.multi_select) fs.append(el("p", "muted small ask-q-hint", "Pick any that apply."));
  var opts = optionsOf(q).slice();
  if (q.other) opts.push({ label: "Other", description: "Your own answer, in your words.", other: true, text: "optional" });
  opts.forEach(function (o, j) {
    var lab = el("label", "ask-opt" + (o.other ? " ask-opt-other" : "")), inp = el("input");
    inp.type = q.multi_select ? "checkbox" : "radio";
    inp.name = id + "-" + i;
    inp.value = o.other ? OTHER : o.label;
    inp.checked = (d.sel[i] || []).indexOf(inp.value) >= 0;
    var txt = el("span", "ask-opt-text"), top = el("span", "ask-opt-label");
    if (j < 9) top.append(el("kbd", null, String(j + 1)), document.createTextNode(" "));
    top.append(document.createTextNode(o.label));
    if (j === 0 && !o.other) top.append(el("span", "ask-rec", "Recommended"));
    txt.append(top);
    if (o.description) txt.append(el("span", "ask-opt-desc", o.description));
    lab.append(inp, txt);
    fs.append(lab);
    if (o.text || o.other) {
      var wrap = el("div", "needs-opt-text"), box = el("input", "ask-other");
      box.type = "text";
      box.maxLength = 1000;
      box.autocomplete = "off";
      box.dataset.for = i + "/" + inp.value;
      box.placeholder = o.other ? "Your own answer" : o.text === "required" ? "What to say (needed)" : "Why (if you like)";
      box.setAttribute("aria-label", (o.other ? "Your own answer" : "Your words for “" + o.label + "”") + ": " + q.question);
      box.value = d.text[box.dataset.for] || "";
      wrap.append(box);
      // "Other" keeps its box in view, as in the request form.
      if (o.other) wrap.classList.add("needs-opt-other");
      fs.append(wrap);
    }
  });
  return fs;
}

// The n-th choice of `fs`: picked, then focus moves to its box (a choice
// that asks for words), the next question, or Send answer.
function pickN(form, fs, n) {
  var sets = Array.prototype.slice.call(form.querySelectorAll("fieldset.ask-q"));
  var inp = fs && fs.querySelectorAll("input[name]")[n - 1];
  if (!inp) return false;
  inp.checked = inp.type === "radio" ? true : !inp.checked;
  inp.dispatchEvent(new Event("change", { bubbles: true }));
  var wrap = inp.closest("label").nextSibling;
  if (inp.checked && wrap && wrap.classList && wrap.classList.contains("needs-opt-text")) { wrap.querySelector("input").focus(); return true; }
  if (inp.type === "checkbox") { inp.focus(); return true; }
  var next = sets[sets.indexOf(fs) + 1];
  if (next) (next.querySelector("input[name]:checked") || next.querySelector("input[name]")).focus();
  else form.querySelector(".needs-send").focus();
  return true;
}

function onKey(form, e, on) {
  var t = e.target;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); on.close(); return; }
  var typing = t.classList && t.classList.contains("ask-other");
  var n = Number(e.key);
  if (!typing && n >= 1 && n <= 9) {
    var fs = (t.closest && t.closest("fieldset.ask-q")) ||
      Array.prototype.filter.call(form.querySelectorAll("fieldset.ask-q"), function (f) { return !f.querySelector("input[name]:checked"); })[0] ||
      form.querySelector("fieldset.ask-q");
    if (pickN(form, fs, n)) { e.preventDefault(); e.stopPropagation(); }
    return;
  }
  if (e.key === "Enter" && t.tagName === "INPUT" && (t.type === "radio" || t.type === "checkbox" || typing)) {
    e.preventDefault();
    e.stopPropagation();
    form.requestSubmit(form.querySelector(".needs-send"));
  }
}

feature({ name: "needs-ask", order: 156 });
