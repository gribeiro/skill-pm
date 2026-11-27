// PM local board: transcript entries, shared by the transcript viewer and the
// detail sheet's Transcript section. Pure helpers plus row builders.
// The API's items (pmtool/transcripts.py) become entries: a tool call and the
// result that answers it (same `ref`) are one entry; everything else is one
// entry per item. Output blocks (plain log lines) show as monospaced text,
// the first PEEK lines until expanded; the exit item ends a run that ended.
// Transcript text is untrusted: every node is built with el() / textContent,
// never as HTML.
import { el } from "/core.js";

export var ROLE = { assistant: "Agent", user: "Prompt", thinking: "Thinking", tool: "Result",
                    system: "System", result: "Result", pm: "PM", output: "Output", runner: "Exit" };
var PEEK = 8, PEEK_CHARS = 800;

// A fresh model: {entries, byRef}.
export function model() { return { entries: [], byRef: {} }; }

// Add the API's `items` to `m`; returns the entries that changed (new ones
// and calls that got their result).
export function addItems(m, items) {
  var touched = [];
  (items || []).forEach(function (it) {
    if ((it.kind === "tool_result" || it.kind === "error") && it.ref && m.byRef[it.ref]) {
      var call = m.byRef[it.ref];
      call.result = it;
      if (it.kind === "error") call.error = true;
      if (touched.indexOf(call) < 0) touched.push(call);
      return;
    }
    var e = { key: "i" + it.i, item: it, result: null, error: it.kind === "error" || (it.kind === "exit" && !!it.error),
              tool: it.kind === "tool_call" || it.kind === "tool_result" };
    if (it.kind === "tool_call" && it.ref) m.byRef[it.ref] = e;
    m.entries.push(e);
    touched.push(e);
  });
  return touched;
}

// The words an entry is searched by.
export function hay(e) {
  var it = e.item, t = it.tool || {};
  return [t.name, t.summary, it.text, e.result ? e.result.text : ""].join("\n").toLowerCase();
}

// Does entry `e` pass filter `f` ({q, only: "all"|"tools"|"errors"})?
export function passes(e, f) {
  if (f.only === "tools" && !e.tool) return false;
  if (f.only === "errors" && !e.error) return false;
  var q = String(f.q || "").trim().toLowerCase();
  if (!q) return true;
  var h = e.hay || (e.hay = hay(e));
  return q.split(/\s+/).every(function (w) { return h.indexOf(w) >= 0; });
}

// One line for a tool call: "Bash · scripts/check.sh".
export function toolLine(it) {
  var t = it.tool || {};
  return (t.name || "Tool") + (t.summary ? " · " + t.summary : "");
}

export function shortText(s, n) {
  s = String(s || "").replace(/\s+/g, " ").trim();
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

// "14:02:09" from an ISO time, or "".
export function clock(iso) {
  var t = Date.parse(iso || "");
  return t ? new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
}

export function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

// "12 messages · 40 tool calls · 1 error", plus " · 3 output blocks" when
// there are some; a plain log (output only) says just that.
export function countsText(c) {
  if (!c) return "";
  var out = c.output || 0, parts = [];
  if (!out || c.messages || c.tool_calls) {
    parts.push(plural(c.messages || 0, "message", "messages"), plural(c.tool_calls || 0, "tool call", "tool calls"),
               plural(c.errors || 0, "error", "errors"));
  } else if (c.errors) parts.push(plural(c.errors, "error", "errors"));
  if (out) parts.push(plural(out, "output block", "output blocks"));
  return parts.join(" · ");
}

// An output block's first lines when it is long, else null.
export function peekText(text) {
  var s = String(text || ""), lines = s.split("\n");
  if (lines.length <= PEEK && s.length <= PEEK_CHARS) return null;
  var head = lines.slice(0, PEEK).join("\n");
  if (head.length > PEEK_CHARS) head = head.slice(0, PEEK_CHARS);
  return { text: head + "\n…", lines: lines.length };
}

// What a copy of the entry holds.
export function copyText(e) {
  var it = e.item;
  if (it.kind === "tool_call") {
    return toolLine(it) + "\n\nInput:\n" + it.text + (e.result ? "\n\nOutput:\n" + e.result.text : "");
  }
  return it.text || "";
}

function cutNote(it) {
  return it.truncated ? "Cut to fit: " + Number(it.size || 0).toLocaleString() + " characters in the original" : "";
}

function pre(label, it) {
  var box = el("div", "tx-block");
  box.append(el("div", "tx-block-label", label));
  box.append(el("pre", "tx-pre", it.text || "(empty)"));
  var note = cutNote(it);
  if (note) box.append(el("div", "tx-cut", note));
  return box;
}

// The row for an entry: an <li> that is focusable (the viewer moves focus
// between rows), with a header line, an optional body and a Copy button.
// opts: {compact} for the sheet's short tail (one line, no controls).
export function row(e, opts) {
  opts = opts || {};
  var it = e.item, kind = it.kind, li = el("li", "tx-row");
  li.dataset.key = e.key;
  li.dataset.kind = kind;
  if (e.error) li.dataset.error = "1";
  if (it.sub) li.dataset.sub = "1";
  var head = el("div", "tx-head"), label;
  if (kind === "tool_call") label = e.error ? "Failed" : !e.result && opts.live ? "Running" : "Tool";
  else if (kind === "error") label = "Error";
  else if (kind === "final") label = "Final report";
  else if (kind === "system") label = "System";
  else if (kind === "output") label = "Output";
  else if (kind === "exit") label = e.error ? "Exit (failed)" : "Exit";
  else label = ROLE[it.role] || it.role || "Note";
  var tag = el("span", "tx-tag", label);
  if (it.sub) tag.textContent += " (sub-agent)";
  head.append(tag);
  var line = kind === "tool_call" || (kind !== "text" && kind !== "final" && it.tool && it.tool.name)
    ? toolLine(it) : shortText(it.text, opts.compact ? 140 : 200);
  var summary = el("span", "tx-line" + (kind === "tool_call" ? " mono" : ""), line);
  head.append(summary);
  var time = el("time", "tx-time", clock(it.ts));
  if (it.ts) time.dateTime = it.ts;
  head.append(time);
  li.append(head);
  if (opts.compact) return li;

  var peek = kind === "output" ? peekText(it.text) : null;
  var expandable = kind === "tool_call" || kind === "tool_result" || kind === "system" ||
                   (kind === "error" && it.role === "tool") || it.role === "thinking" || !!peek;
  var actions = el("div", "tx-actions");
  if (peek) {
    // A long block: its first lines now, the whole block on Show.
    li.append(el("pre", "tx-pre tx-out tx-peek", peek.text));
    var more = el("button", "tx-toggle", "Show all");
    more.type = "button";
    more.setAttribute("aria-expanded", "false");
    more.setAttribute("aria-label", "Show all " + peek.lines.toLocaleString() + " lines of this output");
    more.dataset.act = "toggle";
    actions.append(more);
  } else if (kind === "output") {
    li.append(el("pre", "tx-pre tx-out", it.text || ""));
    var cut = cutNote(it);
    if (cut) li.append(el("div", "tx-cut", cut));
  } else if (kind === "exit") {
    // The line says it all.
  } else if (expandable) {
    var tg = el("button", "tx-toggle", "Show");
    tg.type = "button";
    tg.setAttribute("aria-expanded", "false");
    tg.setAttribute("aria-label", (kind === "tool_call" ? "Show input and output of " : "Show ") + shortText(line, 80));
    tg.dataset.act = "toggle";
    actions.append(tg);
  } else {
    var body = el("div", "tx-prose", it.text || "");
    li.append(body);
    var note = cutNote(it);
    if (note) li.append(el("div", "tx-cut", note));
  }
  var cp = el("button", "tx-copy", "Copy");
  cp.type = "button";
  cp.dataset.act = "copy";
  cp.setAttribute("aria-label", "Copy " + label.toLowerCase() + (it.ts ? " from " + clock(it.ts) : ""));
  actions.append(cp);
  head.append(actions);
  li.setAttribute("aria-label", label + ": " + shortText(line, 120) + (it.ts ? ", " + clock(it.ts) : ""));
  return li;
}

// Show or hide the body of an expandable row (built on first open).
export function toggle(li, e, open) {
  var tg = li.querySelector('[data-act="toggle"]');
  if (!tg) return false;
  var body = li.querySelector(".tx-body");
  if (open === undefined) open = !body || body.hidden;
  var peek = li.querySelector(".tx-peek");
  if (open && !body) {
    body = el("div", "tx-body");
    if (peek) {
      body.append(el("pre", "tx-pre tx-out", e.item.text || ""));
      var note = cutNote(e.item);
      if (note) body.append(el("div", "tx-cut", note));
    } else if (e.item.kind === "tool_call") {
      body.append(pre("Input", e.item));
      body.append(e.result ? pre(e.error ? "Output (failed)" : "Output", e.result)
                           : el("div", "tx-cut", "No output yet"));
    } else body.append(pre(ROLE[e.item.role] || "Text", e.item));
    li.append(body);
  }
  if (body) body.hidden = !open;
  if (peek) peek.hidden = open;
  tg.setAttribute("aria-expanded", open ? "true" : "false");
  tg.textContent = peek ? (open ? "Show less" : "Show all") : open ? "Hide" : "Show";
  return true;
}
