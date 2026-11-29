// PM local board: the squad lead's open question, answered in place in the
// squad's thread (squad-thread.js). The same markup and reading as Ask the
// PM's and the Roadmap's question forms (ask-view.js readAnswers(), its
// CSS in css/200-ask.css): one fieldset per question, a radio or checkbox
// per choice plus "Other" with your own words, number keys pick the n-th
// choice of the question that has focus. What you picked is kept per
// squad and question across polls until it is sent.
import { el, errorText, feature } from "/core.js";
import { OTHER, readAnswers } from "/ask-view.js";

var drafts = {};   // "project/squad/message" -> readAnswers().draft

// q: the thread's `question` ({message, round, questions}); at: {project,
// name}; send(answers) returns a promise.
export function questionForm(q, at, send) {
  var form = el("form", "ask-q-form sq-q-form"), qs = q.questions || [], dk = [at.project, at.name, q.message].join("/");
  form.noValidate = true;
  form.setAttribute("aria-labelledby", "sq-q-title");
  var head = el("p", "ask-round sq-q-title", qs.length === 1 ? "The lead asks you" : "The lead asks you " + qs.length + " questions");
  head.id = "sq-q-title";
  form.append(head);
  var draft = drafts[dk] || {};
  qs.forEach(function (one, i) {
    var fs = el("fieldset", "ask-q"), lg = el("legend"), d = draft[i] || { sel: [], other: "" };
    lg.append(el("span", "ask-q-head", one.header || "Question " + (i + 1)), el("span", "ask-q-text", one.question));
    fs.append(lg);
    if (one.multi_select) fs.append(el("p", "muted small ask-q-hint", "Pick any that apply."));
    (one.options || []).concat([{ label: "Other", other: true }]).forEach(function (o, j) {
      var lab = el("label", "ask-opt"), inp = el("input"), txt = el("span", "ask-opt-text"), top = el("span", "ask-opt-label");
      inp.type = one.multi_select ? "checkbox" : "radio";
      inp.name = "sq-q" + i;
      inp.value = o.other ? OTHER : o.label;
      inp.checked = d.sel.indexOf(inp.value) >= 0;
      if (j < 9) top.append(el("kbd", null, String(j + 1)), document.createTextNode(" "));
      top.append(document.createTextNode(o.label));
      txt.append(top);
      if (o.description) txt.append(el("span", "ask-opt-desc", o.description));
      lab.append(inp, txt);
      fs.append(lab);
      if (o.other) {
        var other = el("input", "ask-other");
        other.type = "text";
        other.maxLength = 1000;
        other.autocomplete = "off";
        other.placeholder = "Your own answer";
        other.setAttribute("aria-label", "Other answer: " + (one.header || one.question));
        other.value = d.other || "";
        other.addEventListener("input", function () { if (other.value.trim()) inp.checked = true; });
        fs.append(other);
      }
    });
    form.append(fs);
  });
  var e = el("p", "field-error");
  e.setAttribute("role", "alert");
  e.hidden = true;
  var row = el("div", "row sq-actions"), go = el("button", "primary", "Send answers");
  go.type = "submit";
  go.id = "sq-answer";
  row.append(go);
  form.append(e, row);
  function keep() { drafts[dk] = readAnswers(form).draft; }
  form.addEventListener("change", keep);
  form.addEventListener("input", keep);
  form.addEventListener("keydown", function (ev) { pick(ev); });
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var got = readAnswers(form);
    if (got.missing >= 0) {
      var h = qs[got.missing].header || qs[got.missing].question;
      e.textContent = "Pick an answer for “" + h + "”, or write your own.";
      e.hidden = false;
      form.querySelectorAll("fieldset.ask-q")[got.missing].querySelector("input").focus();
      return;
    }
    go.disabled = true;
    e.hidden = true;
    send(got.answers).then(function () { delete drafts[dk]; }, function (x) {
      go.disabled = false;
      e.textContent = errorText("Couldn't send the answers: ", x);
      e.hidden = false;
    });
  });
  return form;
}

// Number keys pick the n-th choice of the focused question.
function pick(e) {
  var n = Number(e.key);
  if (!(n >= 1 && n <= 9) || e.ctrlKey || e.metaKey || e.altKey || e.target.classList.contains("ask-other")) return;
  var fs = e.target.closest && e.target.closest("fieldset.ask-q");
  var inp = fs && fs.querySelectorAll("input[name]")[n - 1];
  if (!inp) return;
  e.preventDefault();
  inp.checked = inp.type === "radio" ? true : !inp.checked;
  inp.dispatchEvent(new Event("change", { bubbles: true }));
  if (inp.value === OTHER) fs.querySelector(".ask-other").focus(); else inp.focus();
}

feature({ name: "squad-thread-form", order: 829 });
