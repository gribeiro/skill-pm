// PM local board, knowledge base: agent-written text as DOM nodes, never
// HTML. Entries are written by agents, so nothing here parses markup: text
// becomes text nodes, and only a few plain-text conventions get structure:
//   - a blank line starts a new paragraph (single line breaks stay: the CSS
//     uses pre-wrap);
//   - lines between ``` (or ~~~) fences are a code block;
//   - lines starting with "- ", "* " or "1. " are a list;
//   - a line starting with "#" is a small heading line (a paragraph, so an
//     agent's "#" can't break the page's heading outline);
//   - `code` spans and **bold**;
//   - http(s) URLs become links and the slugs of the project's tasks
//     buttons that open the task, as in comments (/comment-text.js).
// No images, no raw HTML and no other URL schemes (a "javascript:" link is
// just text). A helper module (no mount): kb.js and the views import it.
import { el, ui } from "/core.js";
import { richText } from "/comment-text.js";

var FENCE = /^\s{0,3}(```+|~~~+)/;
var ITEM = /^\s{0,3}([-*+]|\d{1,3}[.)])\s+(.*)$/;
var HEAD = /^\s{0,3}#{1,6}\s+(.*)$/;
var INLINE = /`([^`\n]+)`|\*\*([^*\n]+)\*\*/g;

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
      var list = el(/\d/.test(m[1]) ? "ol" : "ul"), li = null;
      while (i < lines.length && lines[i].trim()) {
        var it = ITEM.exec(lines[i]);
        if (it) {
          li = inline(el("li"), it[2], project);
          list.append(li);
        } else if (li && /^\s/.test(lines[i])) {
          inline(li, "\n" + lines[i].trim(), project);
        } else break;
        i++;
      }
      box.append(list);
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

// The first line of `text`, at most `n` characters (for list rows).
export function firstLine(text, n) {
  var s = String(text || "").replace(/^[\s#>*`~-]+/, "").split("\n")[0].trim();
  return s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;
}
