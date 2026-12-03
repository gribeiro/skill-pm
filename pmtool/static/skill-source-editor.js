// PM local board: explicit source grants for a saved-job editor.
import { el } from "/core.js";
import { sourceStatus, watchSources, writeSource } from "/settings-sources.js";

export function sourceDisclosure(model) {
  return "Selected source text will be sent to " + (model || "the selected model") +
    ". This job can add Knowledge entries and Triage items.";
}

export function buildSourceEditor() {
  const group = el("fieldset", "skills-commands");
  const legend = el("legend", "field-label", "Sources");
  legend.tabIndex = -1;
  const list = el("div", "source-choices");
  const status = el("p", "skills-help", "Loading…");
  status.setAttribute("role", "status");
  const write = el("button", "quiet", "Write a new source with the PM");
  write.type = "button";
  write.onclick = () => writeSource(write);
  group.append(legend, list, status, write);
  const rows = new Map();
  let picked = new Set(), original = new Set(), selected = new Map(), live = null;
  let error;

  function make(source) {
    const node = el("div", "source-choice");
    const label = el("label", "skills-check");
    const box = el("input");
    box.type = "checkbox";
    const text = el("span");
    const remove = el("button", null, "Remove");
    remove.type = "button";
    label.append(box, text);
    node.append(label, remove);
    box.onchange = () => {
      if (box.checked) {
        picked.add(source.id);
        selected.set(source.id, rows.get(source.id).source);
      } else picked.delete(source.id);
      group.dispatchEvent(new Event("change", { bubbles: true }));
    };
    remove.onclick = () => {
      picked.delete(source.id);
      paint();
      group.dispatchEvent(new Event("change", { bubbles: true }));
    };
    return { node, box, text, remove };
  }

  function paint() {
    const choices = new Map((live || []).map(source => [source.id, source]));
    for (const id of picked) {
      if (!choices.has(id) && selected.has(id)) {
        const source = selected.get(id);
        choices.set(id, live ? { ...source, state: "removed" } : source);
      }
    }
    const active = document.activeElement;
    const ownedFocus = group.contains(active);
    let index = 0;
    for (const [id, source] of choices) {
      const row = rows.get(id) || make(source);
      row.source = source;
      rows.set(id, row);
      const removed = source.state === "removed";
      const text = [source.name, source.content,
        source.state !== "ready" || source.paused ? sourceStatus(source) : null].filter(Boolean).join(", ");
      if (row.text.textContent !== text) row.text.textContent = text;
      row.box.checked = picked.has(id);
      row.box.disabled = removed || (!original.has(id) && (source.state !== "ready" || source.paused) && !row.box.checked);
      row.remove.hidden = !removed;
      row.remove.setAttribute("aria-label", "Remove " + source.name);
      if (list.children[index] !== row.node) list.insertBefore(row.node, list.children[index] || null);
      index++;
    }
    for (const [id, row] of rows) {
      if (!choices.has(id)) {
        row.node.remove();
        rows.delete(id);
      }
    }
    if (ownedFocus && document.activeElement !== active) {
      (active.isConnected && !active.disabled && !active.hidden ? active :
        [...rows.values()].find(row => row.box === active && !row.remove.hidden)?.remove || legend)
        .focus({ preventScroll: true });
    }
    status.textContent = error?.message || (choices.size ? "" : live ? "No sources yet." : "Loading…");
    status.hidden = !status.textContent;
  }

  function fill(job) {
    original = new Set(job?.source_ids || []);
    picked = new Set(original);
    selected = new Map((job?.sources || []).map(source => [source.id, source]));
    paint();
  }
  const unsubscribe = watchSources((sources, err) => {
    error = err;
    if (sources) live = sources;
    paint();
  });
  return { group, legend, fill, unsubscribe, values: () => [...picked].sort((a, b) => a - b),
    removed: () => [...picked].some(id => rows.get(id)?.source.state === "removed") };
}
