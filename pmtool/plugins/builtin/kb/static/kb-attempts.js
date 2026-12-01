// PM local board, knowledge base: one attempt of the entry view's timeline
// (kb-entry.js) and the provenance lines. An attempt shows its change, why,
// what was predicted next to what was observed (side by side from 1024 px,
// stacked below: kb.css), its status as a word and a colour (never colour
// alone), the files, and who made it where: the author and host, the task
// (a button that opens its sheet), the run (with a Transcript button when
// one is recorded), the model, the commit and the date. Outcomes are
// append-only, here too: the first outcome stays, each correction is shown
// under it, and the last is the status. Who saw an outcome (claimed by
// the change's author or at merge, or observed by someone else) and
// whether a later outcome confirms or corrects the one before are the
// server's words (kb.py: outcome_basis, check_label, outcome_label,
// status_word), as pm kb show says them. A claimed status is an outlined,
// dashed badge with the word "Claimed" beside it; an observed one is
// filled. An attempt whose claim waits offers Confirm and Refute: your
// click is an observation. A helper module (no mount).
import { $, el, findTask, ui } from "/core.js";
import { metaGap } from "/meta-line.js";
import { openTranscript } from "/transcript.js";
import { textBlock } from "./kb-text.js";
import { button, stamp } from "./kb-list.js";

var STATUS = { worked: ["Worked", "accent"], failed: ["Failed", "danger"], mixed: ["Mixed", "amber"],
               unknown: ["Unknown", "neutral"], pending: ["Awaiting outcome", "progress"] };
var AUTHOR = { you: "you", pm: "the PM", worker: "a worker", lead: "a squad lead", assistant: "the request assistant",
               qa: "QA", agent: "an agent", "pm-facts": "pm itself, from stored facts" };
var HOST = { terminal: "in a terminal", "claude-code": "in Claude Code", codex: "in Codex", antigravity: "in Antigravity",
             "pm-agent": "in an agent pm started", script: "from a script", board: "on the board",
             "import": "(imported from a file)" };

export function statusOf(a) { return a.outcome ? a.outcome.status : "pending"; }

export function badge(status, extra, basis) {
  var s = STATUS[status] || [status, "neutral"];
  var b = el("span", "badge kb-status", s[0] + (extra || ""));
  b.dataset.tone = s[1];
  b.dataset.status = status;
  if (basis) b.dataset.basis = basis;
  return b;
}

function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

// "a worker in Claude Code", "you on the board".
export function who(p) {
  if (!p) return "someone";
  return (AUTHOR[p.author] || p.author || "someone") + (HOST[p.host] ? " " + HOST[p.host] : "");
}

// The gap between two facts, read as ", " (meta-line.js).
function sep(line) { if (line.childNodes.length) line.append(metaGap()); }

// The task, run, model, commit and date of `p`, appended to `line`.
export function provBits(line, p, ctx, transcripts) {
  if (p.task) {
    sep(line);
    var t = findTask(ctx.project + "--" + p.task);
    line.append("task ");
    if (t) {
      var tb = button(p.task, "link kb-task", "task:" + p.task, "Open task " + (t.title || p.task));
      tb.title = t.title || p.task;
      tb.addEventListener("click", function () { if (ui.openDetail) ui.openDetail(t.id, tb); });
      line.append(tb);
    } else line.append(el("code", null, p.task));
    if (p.run !== null && p.run !== undefined) {
      sep(line);
      line.append("run " + p.run);
      var has = transcripts && transcripts[p.task] && transcripts[p.task].indexOf(p.run) >= 0;
      if (has) {
        var tr = button("Transcript", "link kb-transcript", "tx:" + p.task + ":" + p.run,
                        "Transcript of run " + p.run + " of " + p.task);
        tr.addEventListener("click", function () {
          openTranscript({ project: ctx.project, slug: p.task, title: t ? t.title : p.task }, p.run, tr);
        });
        line.append(" ", tr);
      }
    }
  }
  if (p.model) { sep(line); line.append("model ", el("code", null, p.model)); }
  if (p.commit) {
    sep(line);
    var c = el("code", "kb-sha", p.commit.slice(0, 7));
    c.title = p.commit;
    line.append("commit ", c);
  }
  return line;
}

// Who saw an outcome: the server's words (kb.check_label, the same as pm kb
// show and the briefs), never worked out again here. [kind, words]: kind is
// "claimed" or "observed".
export function origin(o) {
  return [o.basis === "observed" ? "observed" : "claimed", cap(o.check || "claimed")];
}

// The attempt's current basis, beside its status: the server's words
// (kb.basis_words): "Claimed, not yet observed" while a claim waits,
// "Observed by qa" once someone else saw it, and for an imported outcome
// what its file says ("Imported claim, not yet observed; the file says observed by qa").
function basisTag(a) {
  var o = a.outcome;
  if (!o) return null;
  var word = a.basis_label ? cap(a.basis_label)
    : o.basis === "observed" ? cap(o.check || "observed") : a.awaiting ? "Claimed, not yet observed" : "Claimed";
  var t = el("span", "kb-basis", word);
  t.dataset.basis = o.basis || "claimed";
  return t;
}

function block(label, text, project, empty) {
  var box = el("div", "kb-field");
  box.append(el("p", "kb-label", label));
  if (text && text.trim()) box.append(textBlock(text, project));
  else box.append(el("p", "kb-none-text", empty));
  return box;
}

function outcomeBox(o, a, i, ctx, transcripts) {
  var box = el("div", "kb-outcome" + (i ? " kb-correction" : ""));
  var head = el("p", "kb-outcome-head");
  if (i) head.append(el("span", "kb-label", (o.label || "Corrected outcome") + ": "));
  head.append(badge(o.status, "", o.basis || "claimed"));
  var org = origin(o), tag = el("span", "kb-origin", org[1]);
  tag.dataset.origin = org[0];
  head.append(" ", tag);
  box.append(head);
  box.append(o.observed && o.observed.trim() ? textBlock(o.observed, ctx.project)
    : el("p", "kb-none-text", "No evidence written."));
  // Who a claim says will observe it (its author's text, shown as text), or
  // that the claim waiting now names nobody (an imported claim whose file
  // says who saw it names someone: kb.said_observed).
  var said = o.file_says && o.file_says !== "claimed";
  if (o.basis !== "observed" && (o.expected_observer || (a.awaiting && i === a.outcomes.length - 1 && !said))) {
    var ob = el("p", "kb-expect");
    ob.dataset.named = o.expected_observer ? "true" : "false";
    if (o.expected_observer) ob.append(el("span", "kb-label", "To be observed by "), o.expected_observer);
    else ob.append("No observer named: nothing is set to check this claim.");
    box.append(ob);
  }
  var line = el("p", "kb-prov");
  line.append(cap(who(o.provenance)));
  // The attempt's line already names the task, model and commit when they are the same.
  var p = o.provenance || {}, q = a.provenance || {};
  var same = p.author === q.author && (p.task || "") === (q.task || "") && (p.run || 0) === (q.run || 0);
  provBits(line, Object.assign({}, p, same ? { task: null, model: null, commit: null } : {}), ctx, transcripts);
  sep(line);
  line.append(stamp(o.created));
  box.append(line);
  return box;
}

// One <li> of the timeline. actions: {outcome(a, correct, btn)} or null
// (a removed entry takes no new outcomes).
export function attemptItem(a, ctx, transcripts, actions) {
  var status = statusOf(a), n = a.outcomes.length;
  var li = el("li", "kb-attempt");
  li.id = "kb-attempt-" + a.seq;
  li.dataset.status = status;
  if (a.outcome) li.dataset.basis = a.basis || "claimed";
  if (a.awaiting) li.dataset.awaiting = "true";
  li.setAttribute("aria-labelledby", li.id + "-h");
  var head = el("div", "kb-attempt-head");
  var h = el("h5", null, "Attempt " + a.seq);
  h.id = li.id + "-h";
  // Confirmed or corrected: the first word in brackets of the server's status word (kb.status_word);
  // who saw it goes in its own tag (basisTag).
  var word = a.status_label || "", paren = word.indexOf(" (");
  var extra = n > 1 && paren > 0 ? " (" + word.slice(paren + 2).split(/[,)]/)[0] + ")" : "";
  head.append(h, badge(status, extra, a.outcome ? a.basis || "claimed" : null));
  var bt = basisTag(a);
  if (bt) head.append(bt);
  li.append(head);
  li.append(block("Change", a.change, ctx.project, ""));
  if (a.rationale && a.rationale.trim()) li.append(block("Why", a.rationale, ctx.project, ""));
  var pvo = el("div", "kb-pvo");
  pvo.append(block("Predicted", a.predicted, ctx.project, "No prediction written."));
  var obs = el("div", "kb-field kb-observed");
  obs.append(el("p", "kb-label", "Observed"));
  if (!n) obs.append(el("p", "kb-awaiting", "Awaiting an outcome: nobody has recorded what this attempt did yet."));
  a.outcomes.forEach(function (o, i) { obs.append(outcomeBox(o, a, i, ctx, transcripts)); });
  pvo.append(obs);
  li.append(pvo);
  if (a.files && a.files.length) {
    var files = el("p", "kb-files");
    files.append(el("span", "kb-label", "Files "));
    a.files.forEach(function (f) { files.append(el("code", null, f), " "); });
    li.append(files);
  }
  var line = el("p", "kb-prov kb-attempt-prov");
  line.append("By " + who(a.provenance));
  provBits(line, a.provenance, ctx, transcripts);
  sep(line);
  line.append(stamp(a.created));
  li.append(line);
  if (actions) {
    var row = el("div", "kb-attempt-actions");
    // A claim that waits: Confirm (you saw it hold) or Refute (you saw it not hold).
    var modes = a.awaiting ? [["confirm", "Confirm", "Confirm the claimed outcome of attempt "],
                              ["refute", "Refute", "Refute the claimed outcome of attempt "]]
      : [[n ? "correct" : "record", n ? "Correct outcome" : "Record outcome",
          (n ? "Correct the outcome of attempt " : "Record the outcome of attempt ")]];
    modes.forEach(function (m) {
      var b = button(m[1], "kb-outcome-btn", (m[0] === "refute" ? "refute:" : "outcome:") + a.seq, m[2] + a.seq);
      b.addEventListener("click", function () { actions.outcome(a, m[0], b); });
      row.append(b);
    });
    li.append(row);
  }
  return li;
}

export function focusById(id) { var n = $(id); if (n) n.focus(); }
