// PM local board, knowledge base: agent-written text as DOM nodes, never
// HTML. Entries are written by agents, so nothing here parses markup: text
// becomes text nodes, and only a few plain-text conventions get structure:
//   - a blank line starts a new paragraph (single line breaks stay: the CSS
//     uses pre-wrap);
//   - lines between ``` (or ~~~) fences are a code block;
//   - lines starting with "- ", "* " or "1. " are a list;
//   - a line starting with "#" is a small heading line (a paragraph, so an
//     agent's "#" can't break the page's heading outline);
//   - a header row, a separator row (|---|:--:|) and rows with "|" are a
//     table (cells are text too; it scrolls sideways on a narrow screen);
//   - `code` spans and **bold** (which may run over a line break);
//   - http(s) URLs become links and the slugs of the project's tasks
//     buttons that open the task, as in comments (/comment-text.js).
// No images, no raw HTML and no other URL schemes (a "javascript:" link is
// just text). A helper module (no mount): kb.js and the views import it.
import { el, ui } from "/core.js";
import { richText } from "/comment-text.js";

var FENCE = /^\s{0,3}(```+|~~~+)/;
var ITEM = /^\s{0,3}([-*+]|\d{1,3}[.)])\s+(.*)$/;
var HEAD = /^\s{0,3}#{1,6}\s+(.*)$/;
var INLINE = /`([^`\n]+)`|\*\*(?=\S)([^*]*?\S)\*\*/g;
var SEP = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function openTask(id) { if (ui.openDetail) ui.openDetail(id, document.activeElement); }

// `text` with its inline marks into `parent`.
export function inline(parent, text, project) {
  var s = String(text == null ? "" : text), last = 0, m;
  INLINE.lastIndex = 0;
  while ((m = INLINE.exec(s))) {
    if (m.index > last) richText(parent, s.slice(last, m.index), project, null, openTask);
    if (m[1] !== undefined) parent.append(el("code", null, m[1]));
    else parent.append(richText(el("strong"), m[2], project, null, openTask));
    last = INLINE.lastIndex;
  }
  if (last < s.length) richText(parent, s.slice(last), project, null, openTask);
  return parent;
}

// A block of text as a div.kb-text of paragraphs, lists and code blocks.
export function textBlock(text, project, cls) {
  var box = el("div", "kb-text" + (cls ? " " + cls : ""));
  var lines = String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n");
  var para = [], i = 0, m;
  function flush() {
    if (para.length) box.append(inline(el("p"), para.join("\n"), project));
    para = [];
  }
  while (i < lines.length) {
    var line = lines[i];
    m = FENCE.exec(line);
    if (m) {
      flush();
      var code = [], end = new RegExp("^\\s{0,3}" + m[1].charAt(0) + "{" + m[1].length + ",}\\s*$");
      for (i++; i < lines.length && !end.test(lines[i]); i++) code.push(lines[i]);
      i++;
      var pre = el("pre");
      pre.append(el("code", null, code.join("\n")));
      box.append(pre);
      continue;
    }
    if (!line.trim()) { flush(); i++; continue; }
    m = ITEM.exec(line);
    if (m) {
      flush();
      var list = el(/\d/.test(m[1]) ? "ol" : "ul"), items = [];
      while (i < lines.length && lines[i].trim()) {
        var it = ITEM.exec(lines[i]);
        if (it) items.push(it[2]);
        else if (items.length && /^\s/.test(lines[i])) items[items.length - 1] += "\n" + lines[i].trim();
        else break;
        i++;
      }
      // Each item's marks at once, so **bold** can run onto its next line.
      items.forEach(function (t) { list.append(inline(el("li"), t, project)); });
      box.append(list);
      continue;
    }
    if (line.indexOf("|") >= 0 && i + 1 < lines.length && SEP.test(lines[i + 1]) &&
        lines[i + 1].indexOf("|") >= 0) {
      flush();
      var rows = [cells(line)], align = cells(lines[i + 1]).map(alignOf);
      for (i += 2; i < lines.length && lines[i].trim() && lines[i].indexOf("|") >= 0; i++) rows.push(cells(lines[i]));
      box.append(table(rows, align, project));
      continue;
    }
    m = HEAD.exec(line);
    if (m) {
      flush();
      box.append(inline(el("p", "kb-text-head"), m[1], project));
      i++;
      continue;
    }
    para.push(line);
    i++;
  }
  flush();
  return box;
}

// A table row's cells: split on "|" (not "\|"), outer pipes dropped.
function cells(line) {
  var s = line.trim(), out = [], cur = "";
  if (s.charAt(0) === "|") s = s.slice(1);
  if (s.slice(-1) === "|" && s.slice(-2) !== "\\|") s = s.slice(0, -1);
  for (var k = 0; k < s.length; k++) {
    var c = s.charAt(k);
    if (c === "\\" && s.charAt(k + 1) === "|") { cur += "|"; k++; }
    else if (c === "|") { out.push(cur.trim()); cur = ""; }
    else cur += c;
  }
  out.push(cur.trim());
  return out;
}

function alignOf(sep) {
  var l = sep.charAt(0) === ":", r = sep.slice(-1) === ":";
  return l && r ? "center" : r ? "right" : "";
}

// rows[0] is the header. A focusable region that scrolls sideways, so a
// wide table never widens the page and can be scrolled from the keyboard.
function table(rows, align, project) {
  var wrap = el("div", "kb-table");
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", "Table: " + rows[0].join(", ").slice(0, 80));
  var t = el("table"), head = el("thead"), body = el("tbody"), width = rows[0].length;
  rows.forEach(function (r, n) {
    var tr = el("tr");
    for (var c = 0; c < width; c++) {
      var cell = inline(el(n ? "td" : "th"), r[c] == null ? "" : r[c], project);
      if (!n) cell.scope = "col";
      if (align[c]) cell.style.textAlign = align[c];
      tr.append(cell);
    }
    (n ? body : head).append(tr);
  });
  t.append(head, body);
  wrap.append(t);
  return wrap;
}

// The first line of `text`, at most `n` characters (for list rows).
export function firstLine(text, n) {
  var s = String(text || "").replace(/^[\s#>*`~-]+/, "").split("\n")[0].trim();
  return s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;
}
