// PM local board: manage folder and program sources from Settings.
import { api, el, enc, eventKind, feature, state } from "/core.js";
import { openAsk } from "/ask.js";
import { announce } from "/keys.js";
import { settingsSection } from "/settings.js";

export const SOURCE_STATUS = {
  proposed: "Proposed", ready: "Ready", changed: "Changed",
  needs_secret: "Needs a secret", failed: "Last try failed", removed: "Removed",
};

const CONTENTS = [["notes", "Notes"], ["mail", "Mail"], ["calendar", "Calendar"], ["other", "Other"]];
const PROTOCOL_NOTE = "pm checked the sample and the item fields. It cannot check that the program " +
  "reads only this place, read-only, or that the fields hold what their names say.";
const LISTING_NOTE = "This list helps you read the code. It cannot prove what the code does.";

export function sourceStatus(source) {
  return source.paused ? "Paused" : SOURCE_STATUS[source.state];
}

export function writeSource(from) {
  openAsk({ from, draftKey: "pm-ask-source-draft", text: "Help me write a source for saved jobs. It should read: ",
    composeHint: "Never type a password here. You will enter it in your terminal." });
}

function sourceURL(source) { return "/api/sources/" + enc(source.name); }

const subscribers = new Set();
let pending, repeat = false;
let list, connect, write, status, dialog;
const rows = new Map();

export function watchSources(listener) {
  subscribers.add(listener);
  refreshSources();
  return () => subscribers.delete(listener);
}

function visible() {
  return state.view === "settings" && state.section === "sources";
}

function refreshSources() {
  if (pending) { repeat = true; return; }
  pending = api("GET", "/api/sources");
  pending.then(({ sources }) => {
    if (repeat) return;
    if (visible()) paint(sources);
    for (const listener of subscribers) listener(sources);
  }, error => {
    if (repeat) return;
    if (visible()) {
      status.textContent = error.message;
      connect.hidden = write.hidden = error.status === 403;
    }
    for (const listener of subscribers) listener(null, error);
  }).finally(() => {
    pending = null;
    if (repeat) {
      repeat = false;
      if (visible() || subscribers.size) refreshSources();
    }
  });
}

function button(text, cls) {
  const node = el("button", cls, text);
  node.type = "button";
  return node;
}

function build(box) {
  const actions = el("div", "row source-actions");
  connect = button("Add a folder", "primary");
  write = button("Write a source with the PM");
  connect.hidden = write.hidden = true;
  connect.onclick = openFolder;
  write.onclick = () => writeSource(write);
  actions.append(write, connect);
  status = el("p", "muted");
  status.setAttribute("role", "status");
  list = el("ul", "source-list");
  box.append(actions, status, list);
}

function makeRow(source) {
  const node = el("li", "source-row");
  const heading = el("h4", null, source.name);
  const details = el("p", "muted"), approval = el("p");
  const controls = el("div", "row");
  const protocol = button("Read the protocol");
  const approve = button("Approve");
  const toggle = button("Pause");
  const remove = button("Remove");
  const row = { node, details, approval, protocol, approve, toggle, remove, source };
  protocol.onclick = () => openReview(row, false);
  approve.onclick = () => openReview(row, true);
  toggle.onclick = async () => {
    if (toggle.getAttribute("aria-disabled") === "true") return;
    toggle.setAttribute("aria-disabled", "true");
    try {
      const path = row.source.paused ? "/resume" : "/pause";
      const { source } = await api("POST", sourceURL(row.source) + path, {});
      announce(sourceStatus(source));
      refreshSources();
    } catch (error) {
      status.textContent = error.message;
      announce(error.message);
    } finally {
      toggle.removeAttribute("aria-disabled");
    }
  };
  remove.onclick = () => openRemove(row);
  controls.append(protocol, approve, toggle, remove);
  node.append(heading, details, approval, controls);
  return row;
}

function approvalText(approval) {
  const date = new Date(approval.created);
  const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" }).format(date);
  const time = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" }).format(date);
  const digest = approval.digest.replace(/^sha256:/, "").slice(0, 12);
  return "Approved by " + (approval.approver === "pm" ? "the PM" : "you") +
    " on " + day + " at " + time + ", version " + digest + ". Read the protocol.";
}

function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

function paint(sources) {
  connect.hidden = write.hidden = false;
  const active = document.activeElement;
  const ownedFocus = list.contains(active);
  const ids = new Set(sources.map(source => source.id));
  sources.forEach((source, index) => {
    const row = rows.get(source.id) || makeRow(source);
    rows.set(source.id, row);
    row.source = source;
    const pending = source.proposed_digest &&
      (source.proposed_digest !== source.approved_digest || source.state === "changed");
    const details = [source.content, sourceStatus(source)];
    if (pending && source.approved_digest) details.push("A new version is waiting");
    setText(row.details, details.join(", "));
    row.approval.hidden = !source.approval;
    if (source.approval) setText(row.approval, approvalText(source.approval));
    row.approve.hidden = !pending;
    setText(row.toggle, source.paused ? "Resume" : "Pause");
    for (const control of [row.protocol, row.approve, row.toggle, row.remove]) {
      control.setAttribute("aria-label", control.textContent + " for " + source.name);
    }
    if (list.children[index] !== row.node) list.insertBefore(row.node, list.children[index] || null);
  });
  for (const [id, row] of rows) {
    if (!ids.has(id)) {
      row.node.remove();
      rows.delete(id);
    }
  }
  if (ownedFocus && (document.activeElement !== active || active.hidden)) {
    (active.isConnected && !active.hidden ? active : connect).focus({ preventScroll: true });
  }
  status.textContent = sources.length ? "" : "No sources yet.";
}

function openDialog(title, action, trigger, submitWork) {
  if (dialog) return null;
  const node = el("dialog", "skills-dialog source-dialog");
  dialog = node;
  const head = el("div", "sheet-head");
  const heading = el("h2", null, title);
  heading.id = "source-dialog-title";
  node.setAttribute("aria-labelledby", heading.id);
  head.append(heading);
  const form = el("form", "skills-form");
  const content = el("div", "skills-editor-fields");
  const footer = el("div", "skills-editor-footer");
  const error = el("p", "field-error");
  error.tabIndex = -1;
  error.hidden = true;
  const actions = el("div", "row skills-editor-actions");
  const cancel = button("Cancel");
  const submit = button(action, "primary");
  submit.type = "submit";
  actions.append(cancel, submit);
  footer.append(error, actions);
  form.append(content, footer);
  node.append(head, form);
  let busy = false;
  cancel.onclick = () => { if (!busy) node.close(); };
  node.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  node.addEventListener("close", () => {
    node.remove();
    dialog = null;
    if (visible()) (trigger.isConnected ? trigger : connect).focus({ preventScroll: true });
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    submit.setAttribute("aria-disabled", "true");
    cancel.setAttribute("aria-disabled", "true");
    error.hidden = true;
    try {
      const message = await submitWork();
      node.close();
      refreshSources();
      if (message) announce(message);
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      error.focus();
      announce(err.message);
    } finally {
      busy = false;
      submit.removeAttribute("aria-disabled");
      cancel.removeAttribute("aria-disabled");
    }
  });
  document.body.append(node);
  return { node, content, cancel, submit };
}

function field(container, label, options) {
  const row = el("label", "field");
  const control = el(options ? "select" : "input");
  if (options) {
    for (const [value, name] of options) control.add(new Option(name, value));
  } else {
    control.required = true;
    control.autocomplete = "off";
  }
  row.append(el("span", "field-label", label), control);
  container.append(row);
  return control;
}

function openFolder() {
  let name, path, content;
  const modal = openDialog("Add a folder", "Add a folder", connect, async () => {
    const { source } = await api("POST", "/api/sources",
      { name: name.value, path: path.value, content: content.value });
    return sourceStatus(source);
  });
  if (!modal) return;
  name = field(modal.content, "Name");
  name.pattern = "[a-z][a-z0-9\\-]{0,39}";
  name.autofocus = true;
  path = field(modal.content, "Folder path");
  content = field(modal.content, "Content type", CONTENTS);
  modal.node.showModal();
}

function openRemove(row) {
  const source = row.source;
  const modal = openDialog("Remove source", "Remove", row.remove, async () => {
    const out = await api("DELETE", sourceURL(source));
    return sourceStatus(out.source);
  });
  if (!modal) return;
  const question = el("p", null, "Remove " + source.name +
    "? Jobs using it will stop and need their source selections updated.");
  question.id = "source-remove-question";
  modal.node.setAttribute("aria-describedby", question.id);
  modal.content.append(question);
  modal.cancel.autofocus = true;
  modal.node.showModal();
}

function appendListing(content, listing) {
  content.append(el("h3", null, "Listing"));
  const checks = [];
  const list = el("ol");
  for (const item of listing) {
    const row = el("li");
    row.value = item.n;
    const description = "Line " + item.line + " " + item.flag +
      (item.detail ? " (" + item.detail + ")" : "");
    if (item.level === "ack") {
      const label = el("label", "skills-check");
      const box = el("input");
      box.type = "checkbox";
      box.required = true;
      label.append(box, el("span", null, "Acknowledge flag " + item.n + " — " + description));
      row.append(label);
      checks.push([item.n, box]);
    } else {
      row.textContent = item.level === "hard" ? "Approval blocked. " + description : description;
    }
    list.append(row);
  }
  content.append(list, el("p", "muted", LISTING_NOTE));
  return checks;
}

async function openReview(row, approve) {
  const source = row.source;
  const trigger = approve ? row.approve : row.protocol;
  let digest, checks;
  const modal = openDialog(approve ? "Approve source" : "Source protocol",
    approve ? "Approve" : "Close", trigger, async () => {
      if (!approve) return "";
      await api("POST", sourceURL(source) + "/approve",
        { digest, acks: checks.filter(([, box]) => box.checked).map(([n]) => n) });
      return "Source approved.";
    });
  if (!modal) return;
  modal.submit.disabled = approve;
  modal.cancel.autofocus = true;
  if (!approve) modal.cancel.hidden = true;
  const loading = el("p", "muted", "Loading…");
  loading.setAttribute("role", "status");
  modal.content.append(loading);
  modal.node.showModal();
  try {
    const data = await api("GET", sourceURL(source) + "/show" + (approve ? "?proposed=1" : ""));
    if (!modal.node.open) return;
    digest = data.digest;
    modal.content.replaceChildren(el("h3", null, "Protocol"), el("pre", null, data.protocol));
    if (data.code === null) return;
    modal.content.append(el("p", "muted", PROTOCOL_NOTE), el("h3", null, "Checks"),
      data.checks === null ? el("p", "muted", "No checks recorded.") :
        el("pre", null, JSON.stringify(data.checks, null, 2)));
    checks = appendListing(modal.content, data.listing);
    if (!approve) checks.forEach(([, box]) => { box.disabled = true; box.required = false; });
    modal.content.append(el("h3", null, "Digest"), el("p", null, digest),
      el("h3", null, "Code"), el("pre", null, data.code));
    modal.submit.disabled = approve && data.listing.some(item => item.level === "hard");
  } catch (error) {
    loading.textContent = error.message;
  }
}

eventKind("skill_source_change", {
  feed: data => data.action === "approved",
  sentence(data) {
    const who = data.approver === "pm" ? "The PM" : "You";
    const version = data.digest.replace(/^sha256:/, "").slice(0, 12);
    return [who + " approved the source " + data.name +
      " (version " + version + "). Read its protocol."];
  },
});
settingsSection({ id: "sources", title: "Sources", order: 46, keywords: "folder program protocol",
  build, show: refreshSources });

feature({ name: "settings-sources", order: 217, onEvents(events) {
  if ((visible() || subscribers.size) && events.some(event => event.kind === "skill_source_change")) {
    refreshSources();
  }
} });
