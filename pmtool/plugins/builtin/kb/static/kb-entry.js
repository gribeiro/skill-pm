// PM local board, knowledge base: one entry (kb.js shows it at
// /kb#entry=SLUG). Read first: the title, then one meta line (kind, slug,
// tags, who added it and when) and the linked tasks; the diagnosis (a problem) or summary, the page or notes;
// then the heart of it, the attempt timeline (kb-attempts.js), oldest
// first, failed attempts shown like the others and the ones awaiting an
// outcome marked; then the change history, folded. Edit, Add attempt and
// Remove come after the title; Remove is a soft delete with Undo in the
// board's toast (/undo.js), and a removed entry says so and offers Restore.
// Attempts and outcomes have no edit: an outcome is corrected by a new one.
// Polls refetch it when kb_* events arrive and redraw only what changed,
// keeping focus. A helper module (no mount).
import { el, findTask, ui } from "/core.js";
import { announce } from "/keys.js";
import { fillMeta } from "/meta-line.js";
import { say, undoable } from "/undo.js";
import { textBlock } from "./kb-text.js";
import { button, headSub, kindLabel, stamp, tally } from "./kb-list.js";
import { attemptItem, who } from "./kb-attempts.js";
import { openAttemptForm, openEntryForm, openOutcomeForm } from "./kb-forms.js";
import { isSpikePage } from "./kb-spike.js";

function historyLine(h) {
  var what = h.action;
  if (what === "edit") what = "Edited " + Object.keys(h.after || {}).sort().join(", ");
  else if (what === "link" || what === "unlink") what = (what === "link" ? "Linked task " : "Unlinked task ") +
    ((h.after && h.after.task) || (h.before && h.before.task) || "");
  else what = { add: "Added", remove: "Removed", restore: "Restored" }[what] || what;
  var li = el("li");
  li.append(what + " by " + who(h.provenance) + " ", stamp(h.created));
  return li;
}

function taskLinks(e, ctx) {
  var p = el("p", "kb-meta-line");
  p.append(el("span", "kb-label", e.tasks.length === 1 ? "Task " : "Tasks "));
  e.tasks.forEach(function (slug, i) {
    if (i) p.append(", ");
    var t = findTask(ctx.project + "--" + slug);
    if (!t) { p.append(el("code", null, slug)); return; }
    var b = button(t.title || slug, "link kb-task", "etask:" + slug, "Open task " + (t.title || slug));
    b.addEventListener("click", function () { if (ui.openDetail) ui.openDetail(t.id, b); });
    p.append(b);
  });
  return p;
}

// The entry view: renders into `box`; returns {project, refresh}.
export function renderEntry(box, ctx, slug) {
  var data = null, error = null, sig = null, histOpen = false, seq = 0, notice = null;
  var back = el("a", "kb-back", "← All entries");
  back.href = ctx.listUrl();
  back.addEventListener("click", function (e) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    ctx.list.from = slug;
    ctx.back();
  });
  var art = el("article", "kb-entry");
  box.replaceChildren(back, art);
  // The page head's one sentence, as on the list (css/820-page-head.css).
  headSub(box, "One entry of what agents working on " + ctx.project + " have learned; workers whose task " +
          "matches it get it in their brief.");
  art.append(el("p", "kb-count", "Loading…"));

  function load() {
    var n = ++seq;
    ctx.api("GET", ctx.board.enc(slug) + "?history=1").then(function (d) {
      if (n !== seq) return;
      data = d;
      error = null;
      draw();
    }, function (err) {
      if (n !== seq) return;
      error = err;
      draw();
    });
  }

  function remove(btn) {
    btn.disabled = true;
    var title = data.title;
    ctx.api("POST", ctx.board.enc(slug) + "/remove", {}).then(function () {
      ctx.back();
      undoable("Removed " + title + ". Agents no longer see it.", function () {
        return ctx.api("POST", ctx.board.enc(slug) + "/restore", {}).then(function () {
          say("Restored " + title + ".");
        }, function (err) { say("Couldn't restore " + title + ": " + err.message); });
      });
    }, function (err) {
      btn.disabled = false;
      announce("Couldn't remove " + title + ": " + err.message);
    });
  }

  function restore(btn) {
    btn.disabled = true;
    ctx.api("POST", ctx.board.enc(slug) + "/restore", {}).then(function () {
      announce("Restored " + data.title + ". Agents see it again.");
      load();
    }, function (err) {
      btn.disabled = false;
      announce("Couldn't restore " + data.title + ": " + err.message);
    });
  }

  function saved(msg, focusK) {
    return function () { announce(msg); load(); art.dataset.focusAfter = focusK || ""; };
  }

  function head(e) {
    var hd = el("header", "kb-entry-head");
    var h = el("h3", "kb-entry-title", e.title);
    h.id = "kb-entry-title";
    h.tabIndex = -1;
    art.setAttribute("aria-labelledby", h.id);
    var acts = el("div", "kb-actions");
    var edit = button("Edit", null, "edit", "Edit " + e.title);
    edit.addEventListener("click", function () { openEntryForm(ctx, e, saved("Saved " + e.title + ".", "edit")); });
    acts.append(edit);
    if (!e.removed && e.kind === "problem") {
      var att = button("Add attempt", null, "attempt");
      att.addEventListener("click", function () {
        openAttemptForm(ctx, e, function (a) { saved("Added attempt " + a.seq + ".", "")(); art.dataset.focusAfter = "outcome:" + a.seq; });
      });
      acts.append(att);
    }
    if (!e.removed) {
      var rm = button("Remove", "kb-remove", "remove", "Remove " + e.title);
      rm.title = "Hide it from lists, search and agents' briefs; you can undo or restore it";
      rm.addEventListener("click", function () { remove(rm); });
      acts.append(rm);
    }
    hd.append(h, acts);
    return hd;
  }

  function meta(e) {
    var box = el("div", "kb-meta");
    var line = el("p", "meta-line kb-facts"), tags = null;
    if (e.tags.length) {
      tags = el("span", "kb-tags");
      e.tags.forEach(function (t) { tags.append(el("span", "tag", t)); });
    }
    var by = el("span", "kb-by");
    by.append("Added by " + who(e.created_by) + " ", stamp(e.created), ", ", stamp(e.updated, "updated "));
    // Facts read aloud apart (meta-line.js).
    fillMeta(line, [el("span", "kb-kind-word", kindLabel(e.kind)), el("code", "kb-slug", e.slug), tags, by]);
    box.append(line);
    if (e.tasks.length) box.append(taskLinks(e, ctx));
    return box;
  }

  function attempts(e) {
    var sec = el("section", "kb-attempts");
    sec.setAttribute("aria-labelledby", "kb-attempts-h");
    var h = el("h4", null, "Attempts");
    h.id = "kb-attempts-h";
    sec.append(h);
    if (!e.attempts.length) {
      sec.append(el("p", "kb-none-text", e.kind === "problem"
        ? "No attempts yet. Each fix an agent tries is added here with why, what it should do and what it did."
        : "A page has no attempts."));
      return sec;
    }
    sec.append(el("p", "kb-tally", tally(e.counts, e.attempts.length, e.claims) + "."));
    var ol = el("ol", "kb-timeline");
    var acts = e.removed ? null : { outcome: function (a, mode, btn) {
      var said = { record: "Recorded the outcome of attempt ", correct: "Corrected the outcome of attempt ",
                   confirm: "Confirmed attempt ", refute: "Refuted attempt " }[mode] || "Saved attempt ";
      var ok = saved(said + a.seq + (mode === "confirm" || mode === "refute"
        ? ": recorded as your observation; the claim is kept." : "."), "outcome:" + a.seq);
      openOutcomeForm(ctx, e, a, mode, function (res) {
        if (!res || !res.already_recorded) { notice = null; ok(); return; }
        // The server already had this observation (a retried request, a
        // second tab): nothing was added. Said under the attempt until its
        // outcomes change, and announced.
        notice = { seq: a.seq, n: res.outcomes.length, text: "Already recorded: attempt " + a.seq +
                   " already has this observation from you, so nothing was added." };
        saved(notice.text, "outcome:" + a.seq)();
      });
    } };
    e.attempts.forEach(function (a) {
      var li = attemptItem(a, ctx, e.transcripts || {}, acts);
      if (notice && notice.seq === a.seq && notice.n === a.outcomes.length) {
        li.insertBefore(el("p", "kb-already", notice.text), li.querySelector(".kb-attempt-actions"));
      }
      ol.append(li);
    });
    sec.append(ol);
    return sec;
  }

  function history(e) {
    var d = el("details", "kb-history");
    d.open = histOpen;
    d.addEventListener("toggle", function () { histOpen = d.open; });
    d.append(el("summary", null, "Change history (" + (e.history || []).length + ")"));
    var ol = el("ol");
    (e.history || []).forEach(function (h) { ol.append(historyLine(h)); });
    d.append(ol);
    return d;
  }

  // Focus what a save asked for (focusAfter), else what had focus.
  function refocus(k) {
    var after = art.dataset.focusAfter;
    delete art.dataset.focusAfter;
    var target = after ? art.querySelector('[data-k="' + after + '"]') : null;
    if (!target && k) target = art.querySelector('[data-k="' + k + '"]') || document.getElementById(k);
    if (target) target.focus({ preventScroll: !after });
    return !!target;
  }

  function draw() {
    var key = JSON.stringify([data, error && error.message, notice]);
    if (key === sig) { refocus(null); return; }
    var first = sig === null || !art.querySelector(".kb-entry-head");
    sig = key;
    var active = document.activeElement, k = active && art.contains(active) ? (active.dataset.k || active.id) : null;
    if (error && (!data || error.status === 404)) {
      art.replaceChildren(el("h3", "kb-entry-title", "Entry not found"),
        el("p", null, error.status === 404 ? "There is no entry " + slug + " in " + ctx.project +
          "'s knowledge base (it may have been deleted for good)." : "Couldn't load it: " + error.message));
      return;
    }
    if (!data) return;
    var e = data, parts = [head(e)];
    if (e.removed) {
      var note = el("div", "kb-removed-note");
      note.setAttribute("role", "note");
      note.append(el("span", null, "Removed "), stamp(e.removed),
                  el("span", null, ". Agents don't see it in lists, search or their briefs. "));
      var r = button("Restore", "primary", "restore", "Restore " + e.title);
      r.addEventListener("click", function () { restore(r); });
      note.append(r);
      parts.push(note);
    }
    parts.push(meta(e));
    // A spike's result (kb-spike.js): its decision, then the whole write-up.
    var spike = isSpikePage(e);
    const sources = e.sources_used && ui.sourceCredit?.(e.sources_used, ctx.project);
    if (sources) parts.push(sources);
    if (e.summary && e.summary.trim()) {
      var s = el("section", "kb-sec" + (spike ? " kb-decision" : ""));
      s.append(el("h4", null, e.kind === "problem" ? "Diagnosis" : spike ? "Decision" : "Summary"), textBlock(e.summary, ctx.project));
      parts.push(s);
    }
    if (e.body && e.body.trim()) {
      var b = el("section", "kb-sec");
      b.append(el("h4", null, e.kind === "page" ? (spike ? "Full write-up" : "Page") : "Notes"), textBlock(e.body, ctx.project, "kb-page-text" + (spike ? " kb-reflow" : "")));
      parts.push(b);
    }
    if (e.kind === "problem" || e.attempts.length) parts.push(attempts(e));
    if ((e.history || []).length) parts.push(history(e));
    art.replaceChildren.apply(art, parts);
    if (!refocus(k) && first && ctx.focus) setTimeout(function () { var h = document.getElementById("kb-entry-title"); if (h) h.focus(); }, 0);
  }

  load();
  return { project: ctx.project, refresh: load };
}
