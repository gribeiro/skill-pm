// PM local board: connect, check and disconnect sources from Settings.
import { api, el, eventKind, feature, state } from "/core.js";
import { announce } from "/keys.js";
import { settingsSection } from "/settings.js";

export const SOURCE_STATUS = {
  unchecked: "Check access", ready: "Ready", needs_access: "Needs access",
  unavailable: "Unavailable", disconnected: "Disconnected",
};
const HOST_ONLY = "This connection is available in its host. Choose a compatible local reader to use it in SkillPM.";
const KEYCHAIN_ERROR = "Could not remove the Keychain item. Disconnect again to retry.";
const TYPES = [
  ["folder", "Folder"], ["imap", "IMAP"], ["apple_notes", "Apple Notes"],
  ["apple_calendar", "Apple Calendar"], ["mcp", "MCP"],
];
const FIELDS = {
  folder: [["root", "Folder path"]],
  imap: [["host", "IMAP server"], ["account", "Account"], ["mailbox", "Mailbox"]],
  apple_notes: [["container_id", "Folder ID"]],
  apple_calendar: [["container_id", "Calendar ID"]],
  mcp: [["port", "Port"], ["server", "Server name"], ["version", "Server version"],
    ["kind", "Content type", ["mail", "notes", "calendar"]], ["scope_id", "Scope ID"]],
};

const subscribers = new Set();
let pending, repeat = false;
let list, connect, status, dialog;
const rows = new Map();
const retries = new Map();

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
      connect.hidden = error.status === 403;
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
  connect = button("Connect source", "primary");
  connect.hidden = true;
  connect.onclick = openConnect;
  status = el("p", "muted");
  status.setAttribute("role", "status");
  list = el("ul", "source-list");
  box.append(connect, status, list);
}

function setup(source) {
  if (source.kind === "imap") {
    return "In your terminal, run pm source set-password " + source.id + ", then check access.";
  }
  if (["apple_notes", "apple_calendar"].includes(source.kind)) {
    return "In the terminal that starts the board, run pm source check " + source.id + " and allow Automation if asked.";
  }
  return "";
}

function makeRow(source) {
  const node = el("li", "source-row");
  const heading = el("h4");
  const details = el("p", "muted");
  const help = el("p", "muted");
  const controls = el("div", "row");
  const check = button("Check access");
  const remove = button("Disconnect");
  const row = { node, heading, details, help, check, remove, source };
  check.onclick = async () => {
    if (check.getAttribute("aria-disabled") === "true") return;
    check.setAttribute("aria-disabled", "true");
    try {
      const { source: checked } = await api("POST", "/api/sources/" + row.source.id + "/check", {});
      announce(SOURCE_STATUS[checked.state]);
      refreshSources();
    } catch (error) {
      status.textContent = error.message;
      announce(error.message);
    } finally {
      check.removeAttribute("aria-disabled");
    }
  };
  remove.onclick = () => openDisconnect(row);
  controls.append(check, remove);
  node.append(heading, details, help, controls);
  return row;
}

function paint(sources) {
  connect.hidden = false;
  const active = document.activeElement;
  const entries = [...sources, ...retries.values()];
  const ids = new Set(entries.map(source => source.id));
  let index = 0;
  for (const source of entries) {
    const row = rows.get(source.id) || makeRow(source);
    rows.set(source.id, row);
    row.source = source;
    row.heading.textContent = source.name;
    row.details.textContent = [source.content_kind, SOURCE_STATUS[source.state]].filter(Boolean).join(", ");
    row.help.textContent = source.disconnected ? KEYCHAIN_ERROR : source.state === "ready" ? "" : setup(source);
    row.help.hidden = !row.help.textContent;
    row.check.hidden = !!source.disconnected;
    row.check.setAttribute("aria-label", "Check access to " + source.name);
    row.remove.setAttribute("aria-label", "Disconnect " + source.name);
    if (list.children[index] !== row.node) list.insertBefore(row.node, list.children[index] || null);
    index++;
  }
  for (const [id, row] of rows) {
    if (!ids.has(id)) {
      row.node.remove();
      rows.delete(id);
    }
  }
  status.textContent = entries.length ? "" : "No sources connected.";
  if (active !== document.body && document.activeElement === document.body) {
    (active.isConnected ? active : connect).focus({ preventScroll: true });
  }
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
      announce(message);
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
  return { node, content, cancel };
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

function openConnect() {
  let name, type, inputs;
  const modal = openDialog("Connect source", "Connect source", connect, async () => {
    const config = Object.fromEntries(inputs.map(([key, input]) =>
      [key, key === "port" ? Number(input.value) : input.value]));
    const { source } = await api("POST", "/api/sources", { name: name.value, kind: type.value, config });
    return SOURCE_STATUS[source.state];
  });
  if (!modal) return;
  name = field(modal.content, "Name");
  type = field(modal.content, "Type", TYPES);
  const fields = el("div", "source-fields");
  modal.content.append(fields);
  function paintFields() {
    fields.replaceChildren();
    inputs = FIELDS[type.value].map(([key, label, options]) =>
      [key, field(fields, label, options?.map(value => [value, value]))]);
    if (type.value === "mcp") {
      fields.prepend(el("p", "muted", HOST_ONLY));
      inputs[0][1].inputMode = "numeric";
    }
  }
  type.addEventListener("change", paintFields);
  paintFields();
  name.autofocus = true;
  modal.node.showModal();
}

function openDisconnect(row) {
  const source = row.source;
  const modal = openDialog("Disconnect", "Disconnect", row.remove, async () => {
    const out = await api("DELETE", "/api/sources/" + source.id);
    if (out.credential_removed === false) {
      retries.set(source.id, out.source);
      return KEYCHAIN_ERROR;
    }
    retries.delete(source.id);
    return SOURCE_STATUS[out.source.state];
  });
  if (!modal) return;
  const question = el("p", null, "Disconnect " + source.name +
    "? Jobs using it will stop and cannot run until their sources are updated. Past results remain.");
  question.id = "source-disconnect-question";
  modal.node.setAttribute("aria-describedby", question.id);
  modal.content.append(question);
  modal.cancel.autofocus = true;
  modal.node.showModal();
}

eventKind("skill_source_change", { quiet: true });
settingsSection({ id: "sources", title: "Sources", order: 46, keywords: "mail notes calendar imap mcp",
  build, show: refreshSources });

feature({ name: "settings-sources", order: 217, onEvents(events) {
  if ((visible() || subscribers.size) && events.some(event => event.kind === "skill_source_change")) {
    refreshSources();
  }
} });
