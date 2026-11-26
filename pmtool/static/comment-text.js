// PM local board: a comment's text as DOM nodes, never HTML. Line breaks
// stay (the CSS uses pre-wrap), http(s) URLs become links and the slugs of
// tasks on this board become buttons that open that task. Everything else is
// a text node, so "<script>" or "<img onerror>" in a comment is just text.
import { el, state } from "/core.js";

// A URL, or a dashed word that may be a task slug.
var TOKEN = /(https?:\/\/[^\s<>"'`]+)|(\b[a-z0-9]+(?:-[a-z0-9]+)+\b)/g;

// Trailing punctuation belongs to the sentence, not the URL.
function trimUrl(url) {
  var m;
  while ((m = /[.,;:!?'")\]]$/.exec(url))) {
    if (m[0] === ")" && url.split("(").length > url.split(")").length - 1) break;
    url = url.slice(0, -1);
  }
  return url;
}

function taskBySlug(project, slug) {
  for (var i = 0; i < state.tasks.length; i++) {
    var t = state.tasks[i];
    if (t.slug === slug && t.project === project) return t;
  }
  return null;
}

// Append `text` to `parent`; `project` scopes slug links, `selfId` (the task
// the text is on) isn't linked, `open(id, button)` opens a linked task.
export function richText(parent, text, project, selfId, open) {
  var s = String(text == null ? "" : text), last = 0, m;
  TOKEN.lastIndex = 0;
  while ((m = TOKEN.exec(s))) {
    var node = null, used = m[0];
    if (m[1]) {
      used = trimUrl(m[1]);
      node = el("a", "th-link", used);
      node.href = used;
      node.target = "_blank";
      node.rel = "noopener noreferrer";
    } else {
      var t = taskBySlug(project, m[2]);
      if (t && t.id !== selfId) {
        node = el("button", "link th-slug", m[2]);
        node.type = "button";
        node.title = t.title || t.slug;
        node.dataset.id = t.id;
        node.addEventListener("click", function (e) { open(e.currentTarget.dataset.id); });
      }
    }
    if (!node) continue;
    if (m.index > last) parent.append(document.createTextNode(s.slice(last, m.index)));
    parent.append(node);
    last = m.index + used.length;
    TOKEN.lastIndex = last;
  }
  if (last < s.length) parent.append(document.createTextNode(s.slice(last)));
  return parent;
}
