// PM local board: ways into the transcript viewer (transcript.js).
//   - cards: a "Transcript" button in the run chip row of a task whose run has
//     one (from /api/transcripts/<project>, refetched when run events come);
//     a card with no chip row gets one (data-tx-row) for the button alone;
//   - T on a focused card, and "View transcript" in the command menu;
//   - the detail sheet: a Transcript section under Runs with the last few
//     items of the latest run that has one, "Open full view", and a button
//     per earlier run.
// The section is built here, next to detail.js's Runs table, so index.html
// needs no change; it follows that table's re-renders (a MutationObserver).
import { $, ALL, api, boardEl, el, enc, eventKind, feature, findTask, state } from "/core.js";
import { registerCommand } from "/cmdk.js";
import { announce, typing } from "/keys.js";
import { openTranscript } from "/transcript.js";
import { addItems, countsText, model, row } from "/transcript-items.js";

var TAIL = 3, FETCH = 8, SHEET_MS = 5000;
var index = {};          // project -> {slug: {run, open}}
var scope = null, inflight = false, again = false, asking = null; // asking: the scope inflight is for
var sheet = { key: null, at: 0, sig: null, seq: 0 };
var box = null;          // the sheet section

eventKind("run_transcript", { task: true, sentence: function (d, T) {
  return d && d.archive ? ["Kept a copy of the transcript of run " + d.run + " of ", T]
                        : ["Recorded where the transcript of run " + (d && d.run) + " of ", T, " is"];
} });

function has(t) { return t && index[t.project] && index[t.project][t.slug] || null; }

// ------------------------------------------------------------ index

function scopeKey() { return state.gen + "|" + state.project + "|" + state.projects.length; }

function loadIndex() {
  if (!state.projects.length) return;
  if (inflight) { again = true; return; }
  inflight = true;
  var sk = asking = scopeKey();
  var names = state.project !== ALL ? [state.project] : state.projects.map(function (p) { return p.name; });
  Promise.all(names.map(function (p) {
    return api("GET", "/api/transcripts/" + enc(p)).then(function (d) { return [p, (d && d.tasks) || {}]; },
                                                         function () { return [p, index[p] || {}]; });
  })).then(function (res) {
    var next = {};
    res.forEach(function (r) { next[r[0]] = r[1]; });
    index = next;
    scope = sk;
    decorate();
  }).then(function () {
    inflight = false;
    if (again || scope !== scopeKey()) { again = false; loadIndex(); }
  });
}

function onEvents(events) {
  if (events.some(function (e) { return /^run_/.test(e.kind || ""); })) loadIndex();
}

// ------------------------------------------------------------ cards

// The card's run chip row; made (where runs.js puts it: before .meta) when
// the card has none, so a plain-log run with no chips still gets a button.
function chipRow(c) {
  var runs = c.querySelector(".runs"), meta = c.querySelector(".meta");
  if (runs || !meta) return runs;
  runs = el("div", "runs");
  runs.dataset.txRow = "";
  meta.before(runs);
  return runs;
}

function unbutton(b) {
  var row = b.parentNode;
  b.remove();
  if (row && "txRow" in row.dataset && !row.children.length) row.remove();
}

// After every board render: give each card's run chip row its button (and
// ask for the index when the scope moved, unless that ask is on its way:
// each render while it was asked it again, 2 on every first load).
function decorate() {
  if (scope !== scopeKey()) { if (!(inflight && asking === scopeKey())) loadIndex(); return; }
  boardEl.querySelectorAll(".card").forEach(function (c) {
    var t = findTask(c.dataset.id), h = has(t), b = c.querySelector(".tx-chip");
    if (!h) { if (b) unbutton(b); return; }
    var runs = b ? b.parentNode : chipRow(c);
    if (!runs) return;
    var label = "View transcript of run " + h.run + ": " + (t.title || t.slug);
    if (b && b.getAttribute("aria-label") === label) return;
    if (!b) {
      b = el("button", "run-chip tx-chip", "Transcript");
      b.type = "button";
      // Mouse and touch only: keyboard users press T on the card (keys.js
      // keeps one control per card in the Tab order).
      b.tabIndex = -1;
      b.addEventListener("click", function (e) {
        e.stopPropagation();
        var task = findTask(c.dataset.id);
        if (task) openTranscript(task, null, c.querySelector(".card-title"));
      });
      runs.append(b);
    }
    b.setAttribute("aria-label", label);
    b.title = label;
  });
}

// T on a focused card (or with the pointer over one).
function onKey(e) {
  if ((e.key !== "t" && e.key !== "T") || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
  if (e.defaultPrevented || e.isComposing || typing(e.target) || document.querySelector("dialog[open]")) return;
  var c = document.activeElement && document.activeElement.closest ? document.activeElement.closest(".card") : null;
  if (!c) c = boardEl.querySelector(".card:hover");
  var t = c && findTask(c.dataset.id);
  if (!t) return;
  e.preventDefault();
  if (!has(t)) { announce("No transcript recorded for " + (t.title || t.slug)); return; }
  openTranscript(t, null, c.querySelector(".card-title"));
}

registerCommand(function (c) {
  var t = c.task && findTask(c.task.id);
  if (!has(t)) return [];
  return [{ id: "transcript", title: "View transcript", group: "Selected task", hint: "T",
            keywords: "agent worker run log conversation tools",
            run: function () { openTranscript(t, null, c.from); } }];
});

// ------------------------------------------------------------ detail sheet

function ensureBox() {
  if (box) return box;
  var runs = $("detail-runs-wrap");
  if (!runs) return null;
  box = el("section", "tx-sheet");
  box.id = "detail-transcript-wrap";
  box.setAttribute("aria-labelledby", "detail-transcript-h");
  box.hidden = true;
  var h = el("h3", null, "Transcript");
  h.id = "detail-transcript-h";
  box.append(h, el("div", "tx-sheet-body"));
  runs.after(box);
  return box;
}

function syncSheet(force) {
  var b = ensureBox(), t = state.openId && findTask(state.openId);
  if (!b) return;
  // The Runs table is hidden until the task's detail says it has runs: a
  // task with none has no transcript to ask for (the route would 404).
  var wrap = $("detail-runs-wrap");
  if (!t || !$("detail").open || (wrap && wrap.hidden)) { b.hidden = true; sheet.key = null; return; }
  var key = t.project + "/" + t.slug, sig = runsSig();
  if (!force && sheet.key === key && sheet.sig === sig && Date.now() - sheet.at < SHEET_MS) return;
  if (sheet.key !== key) { b.hidden = true; b.lastChild.replaceChildren(); }
  sheet.key = key;
  sheet.sig = sig;
  sheet.at = Date.now();
  var seq = ++sheet.seq;
  api("GET", "/api/transcript/" + enc(t.project) + "/" + enc(t.slug) + "?tail=" + FETCH).then(function (d) {
    if (seq !== sheet.seq || state.openId !== t.id) return;
    fillSheet(t, d);
  }, function () {
    if (seq !== sheet.seq) return;
    b.hidden = true; // the server is away: nothing to show
  });
}

// The Runs table's text: changes when a run starts, finishes or ticks.
function runsSig() { var r = $("detail-runs"); return r ? r.textContent.length + ":" + r.querySelectorAll("tr").length : ""; }

function button(text, label, fn) {
  var b = el("button", "tx-open", text);
  b.type = "button";
  if (label) b.setAttribute("aria-label", label);
  b.addEventListener("click", fn);
  return b;
}

function fillSheet(t, d) {
  var body = box.lastChild, r = d.run, parts = [];
  var others = (d.runs || []).filter(function (x) { return x.has_transcript && x.run !== r.run; });
  if (!r.has_transcript && !others.length) {
    parts.push(el("p", "muted small", "No transcript recorded. The PM records one with pm run attach " + t.slug + " --transcript PATH."));
  } else {
    var head = el("p", "tx-sheet-head");
    head.append(el("strong", null, "Run " + r.run), ", " + (r.open ? "Live" : "Finished"));
    if (d.counts) head.append(", " + countsText(d.counts));
    parts.push(head);
    if (d.state === "missing") parts.push(el("p", "tx-msg", d.message + "."));
    else if ((d.items || []).length) {
      var m = model(), ol = el("ol", "tx-list tx-tail");
      ol.setAttribute("aria-label", "Last items of run " + r.run);
      addItems(m, d.items);
      // The last few, leaving out results whose call came before the tail.
      m.entries.filter(function (e) { return e.item.kind !== "tool_result" || !e.item.ref; }).slice(-TAIL)
        .forEach(function (e) { ol.append(row(e, { compact: true, live: r.open })); });
      parts.push(ol);
    } else parts.push(el("p", "muted small", "No items yet."));
    var acts = el("div", "row tx-sheet-acts");
    if (r.has_transcript) {
      acts.append(button("Open full view", "Open the transcript of run " + r.run, function (e) {
        openTranscript(t, r.run, e.currentTarget);
      }));
    }
    others.slice().reverse().forEach(function (x) {
      acts.append(button("Run " + x.run, "Open the transcript of run " + x.run, function (e) {
        openTranscript(t, x.run, e.currentTarget);
      }));
    });
    parts.push(acts);
  }
  // Keep focus on an action button across the refresh.
  var had = box.contains(document.activeElement) ? document.activeElement.getAttribute("aria-label") : null;
  body.replaceChildren.apply(body, parts);
  box.hidden = false;
  if (had) {
    var again2 = body.querySelector('[aria-label="' + had.replace(/"/g, '\\"') + '"]');
    if (again2) again2.focus();
  }
}

function bindTranscriptBoard() {
  document.addEventListener("keydown", onKey);
  var runs = $("detail-runs"), wrap = $("detail-runs-wrap"), dlg = $("detail");
  // Board renders that don't go through ui.render() (filters, drags) end
  // with a childList change on #board, like keys.js watches.
  if (window.MutationObserver) new MutationObserver(decorate).observe(boardEl, { childList: true });
  if (window.MutationObserver && runs && dlg) {
    var mo = new MutationObserver(function () { syncSheet(false); });
    mo.observe(runs, { childList: true, subtree: true, characterData: true });
    mo.observe(wrap, { attributes: true, attributeFilter: ["hidden"] });
    mo.observe(dlg, { attributes: true, attributeFilter: ["open"] });
  }
}

feature({ name: "transcript-board", order: 225, bind: bindTranscriptBoard, onEvents: onEvents, render: decorate,
          taskFetched: function (t) { if (t && t.id === state.openId) syncSheet(false); } });
