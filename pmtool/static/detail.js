// PM local board: the task detail sheet (a modal <dialog>).
import {
  $, LANES, LANE_LABEL, OWNERS, PRIORITIES, ago, api, boardEl, cssEscape, el,
  enc, findTask, needsYou, showNotice, state, ui, when
} from "/core.js";
import { needsReason, reasonKey } from "/needs.js";
import { isRunEvent, showRuns } from "/runs.js";

var dialog = $("detail");
var writeSeq = 0;
var opener = null; // the strip row that opened the sheet, if any

function fillSelect(sel, values, labels) {
  if (sel.options.length) return;
  values.forEach(function (v) { sel.append(new Option(labels ? labels[v] : v, v)); });
}

export function openDetail(id, from) {
  var t = findTask(id);
  if (!t) return;
  opener = from || null;
  state.openId = id;
  state.detailEvents = [];
  showRuns(null);
  $("detail-notes").value = t.notes || "";
  $("detail-notes").dataset.base = t.notes || "";
  $("detail-notes-state").textContent = "";
  renderDetail();
  if (!dialog.open) {
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
  }
  fetchDetail();
}

export function closeDetail() {
  if (dialog.open) {
    if (dialog.close) dialog.close(); else { dialog.removeAttribute("open"); onDialogClosed(); }
  }
}

function onDialogClosed() {
  var id = state.openId;
  state.openId = null;
  var from = opener;
  opener = null;
  if (id) {
    var sel = '[data-id="' + cssEscape(id) + '"]';
    // Back to the strip row it came from (re-rendered since), else the card.
    var c = (from && $("needs-strip").querySelector(".needs-row" + sel)) ||
            boardEl.querySelector(".card" + sel);
    if (c) c.focus();
  }
}

export function fetchDetail() {
  var id = state.openId;
  var t = id && findTask(id);
  if (!t) return Promise.resolve();
  return api("GET", "/api/tasks/" + enc(t.project) + "/" + enc(t.slug)).then(function (data) {
    if (state.openId !== id) return;
    // Runs get their own table, so their raw events are left out here.
    state.detailEvents = ((data && data.events) || []).filter(function (ev) { return !isRunEvent(ev); });
    showRuns((data && data.runs) || [], t);
    renderDetailEvents();
  }, function (err) {
    if (state.openId !== id) return;
    if (err.status === 404) { closeDetail(); return; }
    var list = $("detail-events");
    list.replaceChildren(el("li", "muted", "Couldn't load events: " + err.message));
  });
}

export function renderDetail() {
  var id = state.openId;
  if (!id) return;
  var t = findTask(id);
  if (!t) return;
  var pri = $("detail-pri");
  pri.className = "pri " + (t.priority || "");
  pri.textContent = t.priority || "";
  $("detail-title").textContent = t.title || "Untitled task";
  $("detail-id").textContent = t.project + " / " + t.slug;
  var needsEl = $("detail-needs");
  needsEl.hidden = !needsYou(t);
  needsEl.textContent = needsYou(t) ? "Needs you: " + needsReason(t) : "";
  needsEl.dataset.reason = reasonKey(t);

  var statusSel = $("detail-status"), priSel = $("detail-priority"), ownerSel = $("detail-owner");
  fillSelect(statusSel, LANES.map(function (l) { return l[0]; }), LANE_LABEL);
  fillSelect(priSel, PRIORITIES);
  fillSelect(ownerSel, OWNERS);
  statusSel.value = t.status;
  priSel.value = t.priority;
  ownerSel.value = t.owner;
  var busy = !!state.pending[id];
  $("detail-notes-save").disabled = busy;

  var errEl = $("detail-error");
  errEl.hidden = !state.errors[id];
  errEl.textContent = state.errors[id] || "";

  $("detail-detail-wrap").hidden = !t.detail;
  $("detail-detail").textContent = t.detail || "";

  // Refresh the notes box only when the user hasn't edited it.
  var notes = $("detail-notes");
  if (notes.value === notes.dataset.base) {
    notes.value = t.notes || "";
    notes.dataset.base = notes.value;
  }

  var fields = [
    ["Status", LANE_LABEL[t.status] || t.status],
    ["Owner", t.owner],
    ["Branch", t.branch || "—"],
    ["Depends on", (t.depends_on || []).join(", ") || "—"]
  ];
  if ("sprint" in t) fields.push(["Sprint", t.sprint || "—"]);
  fields.push(["Created", when(t.created)], ["Updated", when(t.updated)], ["ID", t.id]);
  var dl = $("detail-fields");
  dl.textContent = "";
  fields.forEach(function (f) {
    dl.append(el("dt", null, f[0]), el("dd", null, f[1]));
  });
}

function describeEvent(ev) {
  var d = ev.data;
  if (!d || typeof d !== "object") return d ? String(d) : "";
  var parts = [];
  var rest = Object.assign({}, d);
  if ("from" in rest && "to" in rest) {
    parts.push(String(rest.from) + " → " + String(rest.to));
    delete rest.from;
    delete rest.to;
  }
  if (rest.fields && typeof rest.fields === "object") rest = rest.fields;
  else if (rest.changes && typeof rest.changes === "object") rest = rest.changes;
  Object.keys(rest).forEach(function (k) {
    var v = rest[k];
    if (v && typeof v === "object" && "old" in v && "new" in v) {
      v = String(v.old) + " → " + String(v["new"]);
    } else if (v !== null && typeof v === "object") {
      v = JSON.stringify(v);
    }
    v = String(v);
    if (v.length > 140) v = v.slice(0, 140) + "…";
    parts.push(k + ": " + v);
  });
  return parts.join(" · ");
}

function renderDetailEvents() {
  var list = $("detail-events");
  list.textContent = "";
  if (!state.detailEvents.length) {
    list.append(el("li", "muted", "No events yet"));
    return;
  }
  state.detailEvents.forEach(function (ev) {
    var li = el("li");
    li.append(el("span", "kind", ev.kind));
    var tm = el("time", null, ago(ev.ts));
    tm.dateTime = ev.ts || "";
    tm.title = when(ev.ts);
    li.append(tm);
    var text = describeEvent(ev);
    if (text) li.append(el("span", "data", text));
    list.append(li);
  });
}

// ------------------------------------------------------------ writes

// Optimistic write: apply locally, POST, roll back on error. Used by the
// detail sheet and by drag and drop on the board.
export function edit(id, fields) {
  var t = findTask(id);
  if (!t) return Promise.resolve();
  var changed = {};
  Object.keys(fields).forEach(function (k) {
    if (t[k] !== fields[k]) changed[k] = fields[k];
  });
  if (!Object.keys(changed).length) return Promise.resolve();

  var before = {};
  Object.keys(changed).forEach(function (k) { before[k] = t[k]; });
  var seq = ++writeSeq;
  state.pending[id] = Object.assign(state.pending[id] || {}, changed);
  state.pendingSeq[id] = seq;
  delete state.errors[id];
  Object.assign(t, changed);
  ui.render();
  renderDetail();

  var path = "/api/tasks/" + enc(t.project) + "/" + enc(t.slug);
  return api("POST", path, changed).then(function (after) {
    if (state.pendingSeq[id] === seq) {
      delete state.pending[id];
      delete state.pendingSeq[id];
      var cur = findTask(id);
      if (cur && after && after.id === id) Object.assign(cur, after);
    }
  }, function (err) {
    if (state.pendingSeq[id] === seq) {
      delete state.pending[id];
      delete state.pendingSeq[id];
    }
    // Roll back only the fields that still hold this write's values.
    var cur = findTask(id);
    if (cur) {
      Object.keys(changed).forEach(function (k) {
        if (cur[k] === changed[k]) cur[k] = before[k];
      });
    }
    var what = Object.keys(changed).join(", ");
    var msg = "Couldn't update " + what + " of \u201c" + (t.title || t.slug) + "\u201d: " + err.message;
    state.errors[id] = msg;
    showNotice(msg);
  }).then(function () {
    ui.render();
    renderDetail();
  });
}

// ------------------------------------------------------------ wiring

export function bindDetail() {
  ["status", "priority", "owner"].forEach(function (field) {
    $("detail-" + field).addEventListener("change", function (e) {
      if (!state.openId) return;
      var f = {};
      f[field] = e.target.value;
      edit(state.openId, f);
    });
  });
  $("detail-notes").addEventListener("input", function () {
    $("detail-notes-state").textContent = "unsaved";
  });
  $("detail-notes-save").addEventListener("click", function () {
    var id = state.openId;
    if (!id) return;
    var notes = $("detail-notes");
    var value = notes.value;
    $("detail-notes-state").textContent = "saving…";
    edit(id, { notes: value }).then(function () {
      if (state.openId !== id) return;
      var t = findTask(id);
      if (t && t.notes === value) {
        notes.dataset.base = value;
        $("detail-notes-state").textContent = "saved";
      } else {
        $("detail-notes-state").textContent = state.errors[id] ? "not saved" : "";
      }
    });
  });
  $("detail-close").addEventListener("click", closeDetail);
  dialog.addEventListener("close", onDialogClosed);
  dialog.addEventListener("click", function (e) {
    if (e.target === dialog) closeDetail(); // backdrop click
  });
  document.addEventListener("keydown", function (e) {
    // Fallback for browsers without a native modal <dialog>.
    if (e.key === "Escape" && dialog.open && !dialog.showModal) closeDetail();
  });
}
